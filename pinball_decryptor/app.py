"""Application controller — wires the web UI to manufacturer plugins."""

import json
import logging
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time

from . import __version__
from .core import build_output, build_queue, desktop, modpack, update_slots, update_splash
from .core.atomic_file import write_json_atomic
from .core.config import APP_NAME, SETTINGS_FILE
from .core.extract_source import read_extract_source, write_extract_source
from .core.messages import (CardMsg, DoneMsg, LinkMsg, LogLineMsg, LogMsg, PhaseMsg,
                            PrereqMsg, ProgressMsg, StepMsg, UiCallMsg)
from .core.prereqs import check_prerequisite, probes_wsl
from .core.registry import all_manufacturers, get_manufacturer, load_plugins
from .core.updater import (AUTO_DOWNLOAD_DEFAULT, AUTO_DOWNLOAD_KEY,
                           check_for_update, commit_update_macos,
                           download_installer, install_update_macos,
                           launch_installer_windows, restart_wsl_for_update,
                           stage_update_macos, staged_update_ok)
from .webui import compat
from .webui.compat import filedialog, messagebox
from .webui.i18n import translator
from .core import pad_temp

log = logging.getLogger(__name__)

#: the download window's stand-in when there was none to close: Restart to
#: update installs what the background download fetched (PAD-1024)
_NO_DIALOG = type("_NoDialog", (), {"close": staticmethod(lambda: None)})()


#: The form fields that belong to the PROJECT, not to the app (David,
#: 2026-09-26: "all the form entries on any of the tabs should be saved per
#: project"): ``(anchor key, variable, kind, default)``.  The variable is a
#: window attribute, or ``"ns.attr"`` for one only its tab service holds.
#: One rule for every one of them: a project's value wins, including an
#: empty one, and a key the project has never written is the field's
#: DEFAULT - never the last project's value (see
#: :meth:`App.apply_project_fields` for the one migration exception).  The
#: Multi-boot form, the Extract options and the Write file name / build
#: location follow the same rule on rails of their own (a document, a dict,
#: a derived default).  What stays global describes the person or the
#: cabinet, not a card: theme, window, volumes, the Emulate machine row,
#: flashed images, the Default Settings presets, Compare's rows per list.
PROJECT_FIELDS = (
    ("emulate_card", "emulate_card_var", "path", ""),
    ("emulate_savestates", "emulate_savestates_var", "bool", False),
    ("emulate_overrides", "emulate_overrides_var", "bool", False),
    ("ap_emulate_saves", "emulate_ap.saves_var", "bool", True),
    ("bof_emulate_saves", "emulate_bof.saves_var", "bool", False),
    # PAD-2770: play the project's changes, without a Write
    ("ap_emulate_project", "emulate_ap.project_var", "bool", True),
    ("jjp_emulate_project", "emulate_jjp.project_var", "bool", True),
    ("bof_emulate_project", "emulate_bof.project_var", "bool", True),
    ("spooky_emulate_project", "emulate_spooky.project_var", "bool", True),
    ("pb_emulate_project", "emulate_pb.project_var", "bool", True),
    ("dp_emulate_project", "emulate_dp.project_var", "bool", True),
    ("dp_emulate_saves", "emulate_dp.saves_var", "bool", True),
    ("pb_emulate_saves", "emulate_pb.saves_var", "bool", True),
    ("pedretti_emulate_project", "emulate_pedretti.project_var", "bool", True),
    ("pedretti_emulate_saves", "emulate_pedretti.saves_var", "bool", True),
    ("spooky_emulate_saves", "emulate_spooky.saves_var", "bool", False),
    ("emulate_machine_screen", "emulate.emulate_machine_screen_var", "bool", False),
    ("emulate_select", "emulate._select_var", "bool", False),
    ("emulate_topper", "emulate._topper_var", "bool", True),
    ("jjp_emulate_iso", "jjp_emulate_iso_var", "path", ""),
    ("spike1_emulate_card", "spike1_emulate_card_var", "path", ""),
    ("ap_emulate_pkg", "ap_emulate_pkg_var", "path", ""),
    ("bof_emulate_fun", "bof_emulate_fun_var", "path", ""),
    ("dp_emulate_img", "dp_emulate_img_var", "path", ""),
    ("dp_emulate_zip", "dp_emulate_zip_var", "path", ""),
    ("spooky_emulate_file", "spooky_emulate_file_var", "path", ""),
    ("pb_emulate_file", "pb_emulate_file_var", "path", ""),
    ("cgc_emulate_file", "cgc_emulate_file_var", "path", ""),
    ("sam_emulate_file", "sam_emulate_file_var", "path", ""),
    ("pedretti_emulate_file", "pedretti_emulate_file_var", "path", ""),
    ("pinball2000_emulate_file", "pinball2000_emulate_file_var", "path", ""),
    ("compare_a", "compare_a_var", "path", ""),
    ("compare_b", "compare_b_var", "path", ""),
    ("partition_image", "partition_image_var", "path", ""),
    ("modpack_src", "transfer_src_var", "path", ""),
    ("modpack_dst", "transfer_dst_var", "path", ""),
    ("modpack_oldstock", "transfer_oldstock_var", "path", ""),
    ("modpack_newimg", "transfer_newimg_var", "path", ""),
    ("modpack_port_imgs", "port_imgs_var", "path", ""),
    ("modpack_port_out", "port_out_var", "path", ""),
)

#: Fields anchors have carried since they first existed: a project file
#: without one of these says "empty", so even the first launch after an
#: update never fills it from the global copy.
_ALWAYS_ANCHORED = frozenset(("emulate_card", "emulate_savestates",
                              "emulate_overrides"))


def _resolve_startup_manufacturer(manufacturers, settings):
    """The manufacturer to open directly on launch, or ``None`` to show the
    picker.  ``None`` when there's no saved ``last_manufacturer`` (first
    launch) or the saved key no longer maps to a loaded plugin (removed /
    renamed) — either way the picker is the safe fallback."""
    last = settings.get("last_manufacturer")
    if not last:
        return None
    return next((m for m in manufacturers
                 if getattr(m, "key", None) == last), None)


#: Title for both "assignments belong to another folder" warnings (Build and
#: Export Mod Pack).  Deliberately not "Replacements won't be applied": the
#: folder being built usually has recorded replacements of its own that DO get
#: applied, and the old title called that build unmodified.
MISMATCH_TITLE = "Replacements from another folder"


#: Title for "this folder came off a different card than the one you picked".
OTHER_CARD_TITLE = "Different card than this folder came from"


def other_card_message(assets_dir, recorded_name, card_path):
    """Body text for the Build warning that the project folder was extracted
    from a card OTHER than the one being built onto.

    Legitimate and common on its own (that is how a mod moves to a new game
    version), so this is a confirm and not a refusal.  What it has to say is
    the thing the Write never spelled out: a build carries the folder's
    REPLACEMENTS, not the folder's contents, so mods baked into the card the
    folder came off are not in it and do not come along.  A modder rebuilt
    his project onto the stock card to escape a grown sound bank and got a
    stock card back, several editions of work apparently gone, and asked
    three times over whether that was supposed to happen (PAD-176).
    """
    return (f"This project folder was extracted from a different card than "
            f"the one you're building onto.\n\n"
            f"Folder extracted from:\n        {recorded_name}\n\n"
            f"Building onto:\n        {card_path}\n\n"
            f"A build applies this folder's replacements and any file you "
            f"changed in it since the extract.  Everything it does not "
            f"replace comes from the card you're building onto, so mods that "
            f"earlier builds baked into \"{recorded_name}\" will NOT be on "
            f"this card.\n\n"
            f"To carry those earlier mods over, use \"Transfer mods → new "
            f"version...\" with this folder as the old extract.\n\n"
            f"Build anyway?")


def _baked_count(diff):
    """How many changes a compare of two extracts found."""
    return (sum(len(diff["saved"].get(k) or ()) for k in ("audio", "video", "image")) + len(diff["text_rows"])
            + len(diff.get("edited") or ()))


def _next_transfer_pass(then):
    """Run the second pass of a two-pass transfer, if there is one.

    Called from every way a pass can end except a failed apply (see
    ``App._transfer_plan_ready``), so the chain lives in one place rather
    than in six ``if then:`` tails.  Module level, not a method: it needs
    nothing from the app.
    """
    if then is not None:
        then()


def _show_trip(app, trip, from_worker=False):
    """PAD-2476: hand the Mod Pack page a transfer to draw (``core.transfer_groups.trip``), or what to take away:
    ``{"id", "stage": "gone"}`` or ``{"route", "stage": "clear"}``. A window without the page draws nothing."""
    show = getattr(getattr(app, "window", None), "_show_trip", None)
    if show is None or trip is None:
        return
    if from_worker:
        app.msg_queue.put(UiCallMsg(lambda: show(trip)))
    else:
        show(trip)


def _trip_side(folder, name=""):
    """One end of a drawn transfer: its name and the version it holds, "" when that isn't known."""
    from .core import extract_source, version_file
    try:
        ver = extract_source.version_for_dir(folder)[0] or version_file.said_in(
            (extract_source.read_extract_source(folder) or {}).get("input_name"))
    except Exception:                                   # noqa: BLE001 - only a label
        ver = ""
    return {"name": name or os.path.basename(os.path.normpath(folder or "")), "ver": ver}


def recorded_replacement_counts(assets_dir, kinds):
    """``{kind: n}`` of replacements *assets_dir* has recorded in its own
    ``.staged_changes.json``, for each of *kinds* that has any.

    The Build / Export flows fall back to that sidecar whenever the Replace
    tabs' in-memory assignments belong to a different folder
    (``App._sidecar_pending``), so this is what will actually be applied when
    the folder-mismatch warning fires.  Counts the recorded entries rather than
    the live ones: resolving "live" means re-scanning every slot, far too slow
    for a warning the user is waiting on.
    """
    from .core import staged_changes
    saved = staged_changes.load(assets_dir)
    out = {}
    for kind in kinds:
        entries = saved.get(kind)
        if not isinstance(entries, dict):
            continue
        n = sum(1 for path in entries.values()
                if isinstance(path, str) and path)
        if n:
            out[kind] = n
    return out


def replacement_mismatch_message(assets_dir, mismatches, recorded,
                                 action="build"):
    """Body text for the Build / Export "these assignments were made against
    another folder" warning.

    *mismatches* is ``window.replacement_folder_mismatches()`` output —
    ``[(kind, count, folder), ...]``; *recorded* is
    :func:`recorded_replacement_counts` for *assets_dir*.

    Three things the first version of this dialog got wrong, all of which put a
    user in front of a modal he could not act on (PAD-89, screenshot):

    - it named the folder the assignments belong to but NOT the one being
      built, so the two paths could not be compared — which is the only thing
      the dialog is about;
    - it told him to "point the assets folder at the path above", but no tab
      has an editable assets folder.  Every tab's row is a read-only mirror of
      the Extract tab's "Project Folder" (batch 19), so that is the field to
      name; and
    - it said the build "produces an image WITHOUT those changes" even when the
      folder being built has its own recorded replacements, which the build
      does apply from the sidecar.
    """
    is_build = action == "build"
    verb = "building" if is_build else "exporting"
    doing = "Building" if is_build else "Exporting"
    applies = "the build applies" if is_build else "the export includes"
    left_out = "applied" if is_build else "included"
    lines = "\n".join(
        f"  • {n} {kind} replacement(s) — assigned for:\n        {folder}"
        for kind, n, folder in mismatches)
    own = ", ".join("%d %s" % (recorded[kind], kind)
                    for kind, _n, _f in mismatches if kind in recorded)
    if own:
        verdict = (f"The folder you're {verb} has replacements of its own "
                   f"recorded ({own}) and {applies} those.  The ones listed "
                   f"above are not {left_out}.")
    else:
        product = "an image" if is_build else "a mod pack"
        verdict = f"{doing} now produces {product} WITHOUT those changes."
    n_folders = len({folder for _k, _n, folder in mismatches})
    that_one = ("that folder" if n_folders == 1 else "one of those folders")
    return (f"Your Replace-tab assignments were made against a different "
            f"project folder than the one you're {verb}.\n\n"
            f"{doing} from:\n        {assets_dir}\n\n"
            f"{lines}\n\n"
            f"{verdict}\n\n"
            f"To {'build' if is_build else 'export'} {that_one} instead, set "
            f"\"Project Folder\" on the Extract tab to it — every other tab "
            f"follows that field.\n\n"
            f"{'Build' if is_build else 'Export'} anyway?")


class UiQueue(queue.Queue):
    """The worker to UI-loop message queue: a ``put`` wakes the loop.

    The loop used to poll this queue every 100 ms (PAD-797): a worker's
    line, progress or Done waited up to that long, and the idle loop woke
    ten times a second for nothing.  Now ``put`` schedules one drain
    (:meth:`App._poll_queue`) through *schedule* when none is pending; the
    drain clears the flag as it starts, so a put that lands while it runs
    schedules the next one and nothing is ever left waiting.  A put from
    the loop thread itself works the same way (the drain runs after the
    current job).  ``get_nowait`` and friends are the plain queue's, so a
    test can drain it by hand.
    """

    def __init__(self, schedule):
        super().__init__()
        self._schedule = schedule
        self._pending = False
        self._flag = threading.Lock()

    def put(self, item, block=True, timeout=None):
        super().put(item, block, timeout)
        self.wake()

    def wake(self):
        """Schedule a drain unless one is already on its way."""
        with self._flag:
            if self._pending:
                return
            self._pending = True
        self._schedule()

    def drain_started(self):
        """The drain is running: the next put must schedule again."""
        with self._flag:
            self._pending = False


def geometry_from_settings(settings):
    """(width, height, x, y, maximized) from a settings dict's "WxH+X+Y",
    or None when nothing usable is saved."""
    geo = (settings or {}).get("window_geometry") or ""
    m = re.match(r"(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?", str(geo))
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    x = int(m.group(3)) if m.group(3) is not None else None
    y = int(m.group(4)) if m.group(4) is not None else None
    return (w, h, x, y, bool(settings.get("window_maximized")))


def saved_window_geometry():
    """The saved window place read straight from settings.json, for the
    desktop host to open the window BEFORE the App exists (PAD-1545)."""
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return geometry_from_settings(data) if isinstance(data, dict) else None


class App:
    """The run logic behind the web window.  Constructed ON the UI loop
    (``webui.host.build``) with the web UI's context: ``ctx.loop`` is the
    thread the event loop runs on, ``self.root`` (:class:`webui.compat.Root`) its
    ``after`` timers and title, ``self.window`` (:class:`webui.window.
    WebWindow`) the page."""

    def __init__(self, ctx):
        self.ctx = ctx
        ctx.app = self
        # Expose the bundled ffmpeg (imageio-ffmpeg, in the frozen Mac/Linux
        # apps) under the plain name "ffmpeg" on PATH before anything probes
        # for it -- so the per-plugin ffmpeg finders (some verbatim-upstream,
        # uneditable) and the `ffmpeg -version` prerequisite checks all resolve
        # it without a system install.  No-op when the one on PATH can write .ogg.
        from .core.audio import ensure_bundled_ffmpeg_on_path
        ensure_bundled_ffmpeg_on_path()

        load_plugins()
        self._manufacturers = all_manufacturers()
        if not self._manufacturers:
            raise RuntimeError(
                "No manufacturer plugins registered.  Check the install.")

        self.root = compat.Root(ctx)
        # The UI loop is this interface's thread: nothing on it may wait on
        # wsl.exe (core.runtime answers from its cache there).
        from .core import runtime as _runtime
        _runtime.ui_thread_check = ctx.loop.in_loop
        self.msg_queue = UiQueue(
            lambda: self.root.after(0, self._poll_queue))
        # Simon (2026-12-04): each file that had hidden personal data removed says so in the log (core/hidden_data);
        # through the queue, so a worker thread's clean-up reaches the log safely
        # PAD-2594: a run whose WSL does not start asks to restart it, and carries on
        from .core import wsl_rescue as _wsl_rescue
        _wsl_rescue.set_asker(
            self._ask_wsl_restart,
            active=lambda: bool(self.window._is_running()) and not self._cancel_requested,
            say=lambda line: self.msg_queue.put(LogMsg(line, "info")))
        from .core import hidden_data as _hidden_data
        _hidden_data.set_reporter(lambda text, level: self.msg_queue.put(LogMsg(text, level)))
        self.pipeline = None
        self._active_mode = "extract"
        # Set when the user clicks Cancel; checked by the post-job chain
        # (transcribe / music-ID / etc.) so ONE press cancels the running job
        # AND every queued follow-up, instead of one press per chained job.
        # Reset when a new user-initiated run starts.
        self._cancel_requested = False
        self._current_mfr = None
        # Pending (debounced) prereq-check timer id — see
        # _kick_off_prereq_check.  Startup restores the saved input path
        # (which can trigger an era-switch recheck) AND _apply_manufacturer
        # kicks its own check, all within one loop tick; coalescing them keeps
        # the log from showing the "Checking N prerequisites…" block twice.
        self._prereq_after_id = None
        # Replacement-staging failures from the most recent Write run
        # (list of (label, error)); drives the post-build "some replacements
        # were skipped" warning so a partial no-op isn't silent.
        self._staging_failures = []
        # (device_path, image_path) when the running Build should chain a
        # card flash on success (the Build / flash dialog with both sections
        # ticked); None otherwise.  Armed at build dispatch, consumed (and
        # cleared) in _on_done.
        self._chain_flash_after_build = None
        # PAD-1397: the same for Send to machine, (address, image); and a Send's own run under way
        self._chain_send_after_build = None
        self._send_active = False
        # (in_path, out_path) for the SECOND card of a Compare "Extract Both"
        # while the first one runs; None otherwise.  Armed at dispatch,
        # consumed (and cleared) in _on_done, exactly like the flash chain
        # above -- one stale entry firing on an unrelated later run is the
        # failure mode both of these are shaped to avoid.
        self._chain_extract_next = None
        # Path of the loaded/saved .pinproj (shown in the title bar), or None.
        self._project_path = None
        # Detected-game caption for the title bar ("Led Zeppelin v1.22 LE"),
        # or None while nothing is detected.  Set BEFORE the window exists:
        # its construction restores saved paths, whose traces can fire the
        # detected-game callback immediately.
        self._detected_caption = None
        # Dev-only checkout marker: a window running an item/<N> worktree
        # (the /next chooser flow) names it in the title bar, so two open
        # copies can be told apart.  None on main and on every installed
        # copy.  Suppressed under pytest — which checkout the suite runs
        # in must not change what the tests see.
        if "PYTEST_CURRENT_TEST" in os.environ:
            self._checkout_badge = None
            self._rig_badge = ""
        else:
            from .worktree_picker import checkout_badge
            self._checkout_badge = checkout_badge()
            # WHO this window is for (core/rigslot.py): a copy launched for a
            # triage ticket names the ticket. Its RIG is taken at the Emulate
            # tab's Start and given back at Stop (claim_for_run - a rig is
            # held only while it is used), so the rig number is on the tab's
            # rig strip and every window the run opens, not up here. Empty on
            # an ordinary install, which drives rig 0 exactly as before.
            from .core import rigslot
            self._rig_badge = rigslot.title_tag()

        self._settings = self._load_settings_file()
        saved_theme = self._settings.get("theme")
        # Open the rolling on-disk log history for this session (every log
        # pane line is mirrored into it — see core.session_log).
        from .core import session_log
        # PLAN-progress-bar.md PR 4: the log files are written off the loop (a busy drive stood it still mid-Write)
        session_log.start_writer()
        session_log.start_session(__version__)
        # The Stern encoder always runs raw: the "Match audio replacements to
        # the game's callouts" shaper (v0.49) never fixed the hardware click it
        # chased — the real fixes were the blip-free firmware patch + anti-pop
        # seed — so the option was retired from the Advanced dialog (a tester
        # batch 20).  Set before any Write can spawn encode workers (they
        # inherit this env var); the engine keeps the env semantics so tests /
        # manual experiments still work.
        os.environ["PAD_STERN_AUDIO_RAW"] = "1"
        # Apply the saved Advanced audio options (head/tail modes, anti-pop
        # seed) — experiment levers for the Spike 2 click hunt.
        self._apply_audio_advanced_env(
            self._settings.get("audio_advanced") or {})
        # Write tab, Advanced: grow the game program for longer on-screen
        # text (default on).  Mirrored to PAD_STERN_TEXT_GROW before any
        # Write / Build / emulator-override run can read it.
        self._apply_text_grow_env(self._text_grow_setting())
        # Write tab: the SD card size a Stern Spike 2 build is for
        # (plugins/stern/card_size.py).  Mirrored to PAD_STERN_CARD_SIZE the
        # same way; the original's own size leaves the var unset.
        self._apply_card_size_env(self._card_size_setting())
        # Write tab: "Make the image as small as it can be" (PAD-467), the
        # same way: PAD_STERN_CARD_FIT, unset when it isn't ticked.
        self._apply_card_fit_env(self._card_fit_setting())
        # ... and the free room it keeps (PAD-1821): PAD_STERN_CARD_FIT_SPARE.
        self._apply_card_fit_spare_env(self._card_fit_spare_setting())
        # PREVIEW FEATURES (the mode maker ships dark): the codes in settings.json
        # are checked ONCE, here, and the answer is cached for the whole run
        # (core/preview.py).  Before the window, whose Modes tab asks it.
        self._load_preview_codes()

        # First-launch disclaimer.  Boolean flag, unversioned: once the
        # user accepts, they never see it again — including across app
        # updates and reinstalls (the settings dir lives outside the
        # install dir).  The page shows it over everything until it is
        # answered (accept_disclaimer); the session starts after that.
        # Test harnesses set ``PINBALL_SKIP_DISCLAIMER=1``.
        skip_disclaimer = (os.environ.get("PINBALL_SKIP_DISCLAIMER")
                           or "PYTEST_CURRENT_TEST" in os.environ)
        self._need_disclaimer = (not skip_disclaimer and not
                                 self._settings.get("disclaimer_accepted"))

        from .core import overnight
        from .overnight import OvernightRunner
        from .unattended import JobWatch, QueueRunner
        self.jobs = JobWatch(self)
        self.builds = QueueRunner(
            self, os.path.join(os.path.dirname(SETTINGS_FILE), build_queue.FILE_NAME),
            save=not self._capture_run())
        self.overnight = OvernightRunner(
            self, os.path.join(os.path.dirname(SETTINGS_FILE), overnight.FILE_NAME), save=not self._capture_run())
        self.overnight.start()
        from .webui.window import WebWindow, _system_theme
        self.window = WebWindow(ctx, self, self._manufacturers,
                                self._window_callbacks(saved_theme))
        self.window._current_theme = saved_theme or _system_theme()
        ctx.loop.error_hook = self._report_ui_error
        # Per-picker-type last-used folders (see WebWindow.last_browse_dir).
        saved_dirs = self._settings.get("browse_dirs")
        if isinstance(saved_dirs, dict):
            self.window._last_browse_dirs = {
                k: v for k, v in saved_dirs.items() if isinstance(v, str)}
        # Tracks whether the run in flight is a Direct-SSD pipeline,
        # so we can auto-acknowledge the macOS FDA banner after a
        # successful run (empirical proof that Full Disk Access is
        # actually working — that's a more reliable signal than the
        # TCC.db, which is SIP-protected and can't be queried).
        self._current_run_is_direct_ssd = False
        # (input_path, output_dir) of the extract in flight, so a successful
        # run can stamp the output folder with the source image's identity
        # (see core.extract_source / the stale-source banner).
        self._last_extract_io = None
        # Project folder mid-hydrate: set when an extract into an archived
        # project starts (its edits are parked in .hydrate/), consumed by
        # the done-handler to move them back.  See _start_extract.
        self._pending_post_hydrate = None
        # An Auto-name now run (PAD-460) is in flight: it borrows the extract
        # run-state, but none of the extract-completion behaviour applies.
        self._autoname_active = False
        # The window's last un-maximized "WxH+X+Y", kept by the desktop host
        # as the user resizes (webui.host); saved in settings on the way out.
        self._last_normal_geometry = None
        ctx.store.set("shell", zoom=float(self._settings.get("ui_zoom")
                                          or 1.0),
                      theme=self.window._current_theme,
                      disclaimer=bool(self._need_disclaimer),
                      badge=self._checkout_badge or "")

        if not self._need_disclaimer:
            if getattr(ctx, "defer_session", False):
                # PAD-1545: the desktop host has the window up already and
                # its page waits on this constructor.  Opening the last
                # project (a second or more: its ports, tables and card) is
                # the next job on the loop instead of the end of this one,
                # so the page gets its state and draws first.  "opening"
                # keeps the page on its Starting line until the tabs are
                # there (a manufacturer view with no tabs yet says "Nothing
                # to show").
                ctx.store.set("shell", opening=True)
                self.root.after(0, self._start_session_deferred)
            else:
                self._start_session()

    def _report_ui_error(self, text):
        """An exception escaping a UI job (a button's handler, an ``after``
        callback) is REPORTED, never swallowed: a half-finished action with
        no word about it is how a tester's F2 rename renamed the file but
        skipped the list refresh, leaving a row that clicked into nothing
        (batch 23).  One line in the log, the traceback in the session log
        for a bug report.  Wired to the UI loop's ``error_hook``; it never
        raises out of itself."""
        from .core import session_log
        try:
            session_log.append(text)
            last = (text or "").strip().splitlines()[-1:] or ["?"]
            name, _, msg = last[0].partition(": ")
            self.window.append_log(
                "Internal error in %s: %s — the action may be half done; "
                "re-scan the folder to be sure of what the list shows. "
                "The details are in the session log."
                % (name.rsplit(".", 1)[-1], msg or name), "error")
        except Exception:                               # noqa: BLE001
            pass

    def _window_callbacks(self, saved_theme):
        """What the window calls back into the run logic, by name."""
        s = self._settings
        return dict(
            app_title=APP_NAME,
            on_manufacturer_change=self._on_manufacturer_change,
            on_extract=self._start_extract,
            on_extract_cancel=self._cancel,
            on_autoname=self._needs_whole_extract(self._start_autoname),
            on_write=self._needs_whole_extract(self._start_write),
            on_write_cancel=self._cancel,
            on_apply_delta=self._needs_whole_extract(self._start_apply_delta),
            on_revert_all=self._needs_whole_extract(self._start_revert_all),
            on_reset=self._needs_whole_extract(self._start_reset),
            on_flash_image=self._needs_whole_extract(self._start_flash_image),
            on_read_card=self._needs_whole_extract(self._start_read_card),
            on_build_flash=self._needs_whole_extract(self._on_build_flash_request),
            on_build_send=self._needs_whole_extract(self._on_build_send_request),
            on_send_image=self._needs_whole_extract(self._start_send),
            on_grow_test_card=self._needs_whole_extract(self._start_grow),
            on_save_project=self._save_project,
            on_load_project=self._load_project,
            on_close_project=self._close_project,
            on_new_project=self._new_project,
            on_save_project_as=self._save_project_as,
            on_project_properties=self._open_project_properties,
            on_relink_project=self._open_project_relink,
            on_open_project_manager=self._open_project_manager,
            on_open_recent_project=self._open_project_folder_checked,
            recent_projects_provider=self._recent_projects,
            on_project_folder_picked=self._on_project_folder_picked,
            on_folder_state_written=self._on_folder_state_written,
            initial_show_log_history=bool(s.get("show_log_history", True)),
            on_show_log_history_change=self._on_show_log_history_change,
            initial_scenes_own_colours=bool(s.get("scenes_own_colours", False)),
            on_scenes_own_colours_change=self._on_scenes_own_colours_change,
            initial_agent_access=bool(s.get("agent_access", False)),
            on_agent_access_change=self._on_agent_access_change,
            initial_card_images=bool(s.get("card_images", False)),
            on_card_images_change=self._on_card_images_change,
            initial_look_switches=s.get("look_switches") or {},
            on_look_switches_change=self._on_look_switches_change,
            initial_compare_row_limit=s.get("compare_row_limit"),
            on_compare_row_limit_change=self._on_compare_row_limit_change,
            on_stage_pending=self.stage_pending_replacements,
            on_play_project=self.play_project,
            preview_codes_provider=self._preview_codes,
            on_preview_codes_change=self._on_preview_codes_change,
            on_recheck_prereqs=self._recheck_prereqs,
            on_install_prereqs=self._launch_install_prereqs,
            on_back=self._on_back_to_picker,
            on_export=self._needs_whole_extract(self._start_export),
            on_import=self._needs_whole_extract(self._start_import),
            on_import_file=self._needs_whole_extract(self._import_pack_file),
            on_transfer_mods=self._needs_whole_extract(self._start_transfer_mods),
            on_port_mods=self._needs_whole_extract(self._start_port_mods),
            on_whats_new=self._start_whats_new,
            on_theme_change=self._on_theme_change,
            initial_theme=saved_theme,
            on_check_updates=self._check_for_update_now,
            on_install_update=self._install_update,
            on_update_not_now=self._cancel_pending_restart,
            on_update_restart_now=self._restart_with_ready_now,
            initial_fda_acknowledged=bool(
                s.get("macos_fda_acknowledged", False)),
            on_fda_acknowledge=self._on_fda_acknowledge,
            initial_column_widths=s.get("column_widths", {}),
            on_column_widths_change=self._on_column_widths_change,
            initial_admin_warning_collapsed=bool(
                s.get("admin_warning_collapsed", False)),
            on_admin_warning_collapsed_change=(
                self._on_admin_warning_collapsed_change),
            initial_voice_quality=s.get("voice_quality"),
            on_voice_quality_change=self._on_voice_quality_change,
            initial_update_interval=s.get("update_check_hours"),
            on_update_interval_change=self._on_update_interval_change,
            initial_old_versions=s.get("old_versions_keep"),
            on_old_versions_change=self._on_old_versions_change,
            initial_update_auto_download=bool(
                s.get(AUTO_DOWNLOAD_KEY, AUTO_DOWNLOAD_DEFAULT)),
            on_update_auto_download_change=(
                self._on_update_auto_download_change),
            initial_autosave_interval=s.get("autosave_minutes"),
            on_autosave_interval_change=self._on_autosave_interval_change,
            initial_audio_advanced=s.get("audio_advanced") or {},
            on_audio_advanced_change=self._on_audio_advanced_change,
            initial_text_grow=self._text_grow_setting(),
            on_text_grow_change=self._on_text_grow_change,
            initial_card_size=self._card_size_setting(),
            on_card_size_change=self._on_card_size_change,
            initial_card_fit=self._card_fit_setting(),
            on_card_fit_change=self._on_card_fit_change,
            initial_card_fit_spare=self._card_fit_spare_setting(),
            on_card_fit_spare_change=self._on_card_fit_spare_change,
            on_detected_game_change=self._on_detected_game_change,
            on_audio_profile=self._on_audio_profile_request,
            on_partition_image_opened=self._on_partition_image_opened,
            on_compare_run=self._on_compare_run,
            on_extract_both=self._start_extract_both,
            initial_default_presets=s.get("default_settings_presets", {}),
            on_default_presets_change=self._on_default_presets_change,
            initial_flash_choices=s.get("flash_choices", {}),
            on_flash_choices_change=self._on_flash_choices_change,
            initial_flashed_images=s.get("flashed_images", []),
            on_flashed_images_change=self._on_flashed_images_change,
            initial_donations=s.get("donations") or {},
            on_donations_change=self._on_donations_change,
            initial_report=s.get("report") or {},
            on_report_change=self._on_report_change,
            on_ui_zoom_change=self._on_ui_zoom_change,
            on_running_change=self._on_running_change,
            on_progress=self.jobs.progress,
            initial_keep_awake=bool(s.get("keep_awake", True)),
            on_keep_awake_change=self._on_keep_awake_change,
            initial_job_notice=bool(s.get("job_notice", True)),
            on_job_notice_change=self._on_job_notice_change,
            on_picks_listed=self._early_poke,
            initial_language=s.get("ui_language"),
            on_language_change=self._on_language_change,
        )

    def _start_session_deferred(self):
        from .core import session_log
        # PAD-1546: the lines the restore logs are written to the session and
        # project logs in one piece once the tabs are on their way to the page
        # (one open of each file, not two a line: about 0.1 s on this PC)
        with session_log.batched():
            try:
                self._start_session()
            finally:
                self.ctx.store.set("shell", opening=False)

    def _start_session(self):
        """Everything after the window exists: at startup, or once the
        first-launch disclaimer has been accepted."""
        # Start where the user left off: most users work one machine at a
        # time, so the saved last_manufacturer opens directly (the header's
        # home button returns to the picker; the always-visible manufacturer
        # header keeps "which mfr am I on" unambiguous).  First launch — or
        # a saved key that no longer loads — starts at the picker.
        last_mfr = _resolve_startup_manufacturer(
            self._manufacturers, self._settings)
        if last_mfr is not None:
            self._apply_manufacturer(last_mfr)
        else:
            self.window.show_picker()
        self._session_started = True
        self._early_start()
        self._keeper_start()
        self._poll_queue()
        # Compose (not overwrite) the title: the manufacturer restore above
        # may already have detected the saved card and set its caption —
        # a bare title() here would clobber it, and the caption-change guard
        # in _on_detected_game_change would then suppress every identical
        # re-detection (caught in the v0.79.0 screenshot pass).
        self._refresh_title()
        self._log_preview_startup()
        self.root.after(1500, self._check_for_update)
        if not os.environ.get("PAD_UI_NO_UPDATE_CHECK"):
            # captures and tests never delete the PC's real files
            self.root.after(2500, self._prune_old_versions, True)
        if not os.environ.get("PAD_UI_NO_UPDATE_CHECK") or os.environ.get(
                "PAD_PAYLOAD_DIR"):
            # a payload folder named on purpose is a scratch one: a capture
            # may tidy it (PAD-1595's own proof shot does)
            self.root.after(3000, self._prune_payload_cache)
        self._schedule_autosave()
        # PAD-1514: a card image double-clicked in Explorer started this run
        pending = getattr(self.ctx, "open_image", None) if getattr(
            self, "ctx", None) is not None else None
        if pending:
            self.ctx.open_image = None
            self.root.after(0, self.open_image, pending)
        # PAD-1563: this run is a Restart as administrator from a Direct-SSD
        # tab; it opens back on that tab with From SSD picked
        resume = getattr(self.ctx, "direct_ssd", None) if getattr(
            self, "ctx", None) is not None else None
        if resume:
            self.ctx.direct_ssd = None
            self.root.after(0, self._resume_direct_ssd, resume)

    def open_image(self, path):
        """A card image handed in from outside (Explorer's double-click,
        PAD-1514): switch to the manufacturer and era it belongs to and open
        the Flash image dialog with it in, so a card and Write are all that is
        left.  Before the first-launch disclaimer is answered it waits for
        the session.  Returns whether the image was taken."""
        path = os.path.abspath(str(path or ""))
        if not os.path.isfile(path):
            messagebox.showerror("Open image",
                                 "This file is not there any more:\n" + path)
            return False
        if not getattr(self, "_session_started", False):
            self.ctx.open_image = path
            return True
        try:
            if self.ctx.host is not None:
                self.ctx.host.bring_to_front()
        except Exception:                               # noqa: BLE001
            pass
        if path.lower().endswith(".padgame"):           # PAD-2287: a custom game's details, no image
            return bool(self.window.games_add_file(path))
        from .webui import open_image as _oi
        mfr, game = _oi.detect(self._manufacturers, path)
        name = os.path.basename(path)
        if mfr is None:
            mfr = self._current_mfr
            if mfr is None or not mfr.flash_offered(path):
                messagebox.showerror(
                    "Open image",
                    "PAD does not recognize %s as a card image of a machine "
                    "it can write. Pick the manufacturer, then use Write's "
                    "Flash image to write it anyway." % name)
                return False
            self.window.append_log(
                "[open] %s is not an image PAD recognizes; it opens for %s "
                "as it is." % (name, mfr.display))
        if not mfr.capabilities.flash_image:
            messagebox.showinfo(
                "Open image",
                "%s is a %s image, and PAD does not write %s cards." % (
                    name, mfr.display, mfr.display))
            return False
        if not mfr.flash_offered(path):
            messagebox.showinfo(
                "Open image",
                "%s is for a game that does not run from an SD card, so there "
                "is no card to write it to." % name)
            return False
        if self._current_mfr is not mfr:
            self._on_manufacturer_change(mfr)
        era = getattr(game, "era", "") if game is not None else ""
        if (era and hasattr(mfr, "set_era")
                and getattr(mfr, "current_era", "") != era):
            self.window.set_era(era)
        opener = getattr(self.window, "_open_flash_dialog", None)
        if opener is None:
            return False
        return bool(opener(initial_image=path, opened_file=True))

    def accept_disclaimer(self, accepted):
        """The first-launch disclaimer, answered on the page.  Declining
        quits."""
        if not accepted:
            self.ctx.host.quit() if self.ctx.host else None
            return False
        self._settings["disclaimer_accepted"] = True
        try:
            os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
            write_json_atomic(SETTINGS_FILE, self._settings)
        except OSError:
            pass
        self._need_disclaimer = False
        self.ctx.store.set("shell", disclaimer=False)
        self._start_session()
        return True

    def _capture_run(self):
        """Captures and tests (PAD_UI_CAPTURE) run against copies of the
        user's settings but REAL project folders: nothing may be written back
        into a project or the settings on the way out."""
        return bool(os.environ.get("PAD_UI_CAPTURE"))

    def _save_session_state(self):
        """Everything this session would otherwise lose: the open project's
        anchor, and the global settings.

        THE QUIT IS THE ONLY SAVE-POINT SOME OF THIS HAS.  The Emulate tab's
        card path is project state, and the Multi-boot tab's WHOLE FORM - the
        card path, the image list with every field of every row, the menu - is
        set up over an evening with nothing else writing it.  So this is not
        "tidy up on the way out"; it is the one moment that form becomes real,
        and it must not sit behind anything that can be interrupted.

        Best-effort and idempotent: safe to call twice, and a failure here may
        never stop the close (or the update) that asked for it.  A capture
        run (:meth:`_capture_run`) writes nothing.
        """
        if self._capture_run():
            return
        try:
            App.save_project_state(self, self._project_path)
        except Exception:
            pass
        try:
            self._save_settings()
        except Exception:
            pass

    def _on_close(self):
        # ONCE.  An update's quit runs this itself and then closes the window
        # (_close_for_update), and the window's own close runs it again; a
        # second emulator shutdown would go through wsl.exe and boot the VM
        # the first one has just shut down.
        if getattr(self, "_closed", False):
            return
        self._closed = True
        # THE SESSION'S STATE IS WRITTEN FIRST, BEFORE ANYTHING THAT BLOCKS.
        # It used to be written after the emulator shutdown below, and that
        # shutdown runs through wsl.exe and is bounded in TENS of seconds - so
        # on the one quit that is racing another process, the race was lost.
        # An in-app update is exactly that quit: its installer is already
        # running with /FORCECLOSEAPPLICATIONS and ends this process as soon as
        # the copy starts, and on Linux the successor AppImage is already up
        # and reading settings.json.  Whatever it killed or overtook was an
        # evening of Multi-boot work, because the quit is the only save-point
        # that form has (BEN, Discord @ben01434, PAD-188: "I add a random image
        # as one of my images in a multiboot collection ... I use the built in
        # updater ... the original single images are still there but the random
        # one is gone" - the singles were the last clean quit's; everything
        # from the session that updated was never written).
        #
        # Nothing below changes anything this writes, so first costs nothing.
        # (A build queue leaves its own project out of it: PAD-2291.)
        builds, jobs = getattr(self, "builds", None), getattr(self, "jobs", None)
        if builds is not None:
            builds.close()
        if getattr(self, "overnight", None) is not None:
            self.overnight.close()
        self._save_session_state()
        if jobs is not None:
            jobs.close()
        try:
            self._early_stop()
        except Exception:
            pass
        try:
            self._keeper_stop()                 # PAD-2343: how the project was left
        except Exception:
            pass
        # Stop any preview that's still playing -- an ffplay child is a
        # separate OS process and keeps playing the sound after the window
        # is gone unless we kill it first.
        try:
            self.window.stop_all_preview_playback()
        except Exception:
            pass
        # Quitting PAD takes the emulator down WITH it: the game window and
        # the virtual playfield must not survive as orphans behind a vanished
        # control surface (the guest alone burns ~140% CPU forever).
        # Blocking, bounded, best-effort.
        try:
            self.window.emulate_shutdown()
        except Exception:
            pass
        # Closing for an in-app update also shuts WSL down (PAD-150).  Last,
        # because the emulators stop through wsl.exe above and would boot the
        # VM again, and after the settings, because the installer may close
        # this process while the shutdown runs.
        try:
            self.window.close()
        except Exception:
            pass
        if getattr(self, "_restart_wsl_on_close", False):
            self._quit_key_server_for_update()
            self._restart_wsl_for_update()
        else:
            # PAD-1458: the space freed inside the app's WSL disks goes back
            # to Windows once this process is gone (a hidden helper decides:
            # weekly, 20 GB spare, nothing running).  Never on an update's
            # close: the installer is about to replace the helper's files.
            try:
                from .core import disk_giveback
                disk_giveback.start_after_close()
            except Exception:
                pass
        # A question still open on the page must not hold the loop.
        self.ctx.dialogs.cancel_all()

    def _close_for_update(self):
        """An update's quit: close down as the window's X does, then end the
        process, which the update is waiting for.

        PAD-1032 (David: "Trying to restart my pad app after update locally
        and it never does").  In the web UI :meth:`_on_close` is what the
        window's close RUNS - it does not close the window.  The old in-app
        update never noticed, because its installer force-closes the app
        (/FORCECLOSEAPPLICATIONS); Restart to update's swap helper only waits
        for this process to exit, so the app sat there with its window up
        and the helper gave up after three minutes.  Same for the macOS swap,
        which waits for the pid with no limit at all."""
        if getattr(self, "ctx", None) is not None:
            self.ctx.updating = True        # PAD-2776: PAD in the tray ends too
        self._on_close()
        host = getattr(getattr(self, "ctx", None), "host", None)
        quit_ = getattr(host, "quit_for_update", None)
        if quit_ is not None:
            quit_()

    # ------------------------------------------------------------------
    # Queue polling — bridge background threads to the UI loop.
    # ------------------------------------------------------------------

    #: The longest one turn of :meth:`_poll_queue` hands messages on before
    #: the loop's other work gets its turn (seconds).
    POLL_TURN_S = 0.05

    def _poll_queue(self):
        # A TURN ENDS, EMPTY QUEUE OR NOT (PAD-505, DragonRR: "PAD locked up
        # ... Needs visual sign that it is working").  Emulate's Start staging
        # a whole game's pictures under a color profile logs two lines a
        # picture, 11,622 for Godzilla's 5,811, and on a busy PC the worker
        # put them here faster than this loop wrote them out.  The turn ran
        # until the queue was empty, so it did not end: 89 s on end in a
        # stand-in of his PC, and every other job on this one loop waited
        # behind it - the State line's paint (it sat at "Converting
        # pictures: 5 of 5,811" while the log scrolled on), every button,
        # Send log.  Now a turn stops after POLL_TURN_S and the next comes
        # straight after whatever else is waiting, and the turn's log lines
        # reach the log files in one write, not two file opens a line.
        #
        # A turn starts when a worker's put wakes the loop (UiQueue,
        # PAD-797), not on a 100 ms poll: the flag is cleared here, first,
        # so a put that lands during this turn schedules the next one.
        from .core import session_log
        q = self.msg_queue
        started = getattr(q, "drain_started", None)
        if started is not None:
            started()
        deadline = time.monotonic() + self.POLL_TURN_S
        more = False
        with session_log.batched():
            try:
                while True:
                    if time.monotonic() >= deadline:
                        more = True
                        break
                    msg = self.msg_queue.get_nowait()
                    if isinstance(msg, LogMsg):
                        self.window.append_log(msg.text, msg.level)
                    elif isinstance(msg, LinkMsg):
                        self.window.append_log_link(msg.text, msg.url)
                    elif isinstance(msg, PhaseMsg):
                        self.window.set_phase(msg.index, mode=self._active_mode)
                    elif isinstance(msg, ProgressMsg):
                        self.window.set_progress(
                            msg.current, msg.total, msg.desc, mode=self._active_mode)
                    elif isinstance(msg, LogLineMsg):
                        self.window.update_log_line(msg.key, msg.text, msg.level)
                    elif isinstance(msg, StepMsg):
                        self.window.set_step(msg.no, msg.of, msg.label, msg.pct, mode=self._active_mode)
                    elif isinstance(msg, CardMsg):
                        self.window.set_card(msg.card)
                    elif isinstance(msg, DoneMsg):
                        self._job_done(msg.success, msg.summary)
                    elif isinstance(msg, UiCallMsg):
                        # A UI call whose target went away while it was queued
                        # must not stop the polling.
                        try:
                            msg.fn()
                        except Exception:
                            log.exception("a queued UI call failed")
                    elif isinstance(msg, PrereqMsg):
                        # Drop stale results if the user switched mfrs while
                        # the worker was still running.
                        if (self._current_mfr is not None and
                                self._current_mfr.key == msg.mfr_key):
                            self.window.set_prereq_result(
                                msg.result.name, msg.result.ok,
                                msg.result.message, msg.result.install_hint)
            except queue.Empty:
                pass
        if more:
            # straight back after the others' turn (once: a put that already
            # scheduled the next turn is not doubled)
            wake = getattr(q, "wake", None)
            if wake is not None:
                wake()
            else:
                self.root.after(0, self._poll_queue)

    # ------------------------------------------------------------------
    # Manufacturer switching
    # ------------------------------------------------------------------

    def _on_manufacturer_change(self, mfr):
        if self._current_mfr is not None:
            # The project being left keeps what is on screen (its Emulate
            # card, Multi-boot form...): the switch restores the other
            # manufacturer's project straight over it.
            App.save_project_state(self, self._project_path)
            if not App._queue_driving(self):
                self._save_manufacturer_paths(self._current_mfr.key)
        self._apply_manufacturer(mfr)
        # Persist immediately so a crash before _on_close doesn't lose
        # the user's most-recent manufacturer choice.
        self._save_settings()

    def _on_back_to_picker(self):
        """User clicked Back -> return to the manufacturer picker."""
        # Save the current mfr's paths so they're preserved across
        # picker -> re-enter cycles.  Don't clear _current_mfr; the
        # picker doesn't know about it and apply_manufacturer() reuses
        # _current_mfr to detect mfr-changes.
        if self._current_mfr is not None:
            self._save_manufacturer_paths(self._current_mfr.key)
            self._save_settings()
        self.window.show_picker()

    def _apply_manufacturer(self, mfr):
        self._current_mfr = mfr
        self._load_manufacturer_paths(mfr.key)
        App._recover_project(self, self._project_folder())
        # The restored folder may already BE a project — put it (back) in
        # the title bar.  Without this, a restart showed the detected card's
        # caption while every tab pointed at the loaded project, and the
        # title only healed on the next explicit Save/Open (a tester: "the
        # title bar the project name did not update but in the properties
        # you can see the location").  A non-project folder clears it so a
        # manufacturer switch can't keep the previous game's project name.
        from .core import project_file
        folder = self._project_folder()
        is_project = bool(folder) and project_file.has_anchor(folder)
        self._set_loaded_project(folder if is_project else None)
        # The Emulate tab's card path comes back the same way the tabs' paths
        # do.  THIS is the line the field was missing: the quit-time save has
        # always written it, and _apply_project_folder has always read it, but
        # that only runs on an explicit Project -> Open — so on an ordinary
        # startup the path sat in the anchor and was never fetched, and "Card
        # image to run" was empty every launch.
        # The launch's restore may take a field's global copy once (the
        # project open at the last quit); a manufacturer switch later in the
        # session may not.
        startup = not getattr(self, "_session_started", False)
        self._restore_emulate_card(folder if is_project else "", startup)
        # The Multi-boot tab's whole FORM rides the same rail - a document
        # rather than one path, because that tab is a card path, an image
        # list and a menu, and rebuilding all of it every launch is what
        # David asked us to stop doing.  Its own call rather than a line
        # inside the one above: that one returns early on a window with no
        # Emulate tab, and this must not hang off that.
        self.restore_multiboot_state(folder if is_project else "")
        anchor = None
        if is_project:
            try:
                anchor = project_file.load_anchor(folder)
            except (OSError, ValueError):
                anchor = None
        set_opts = getattr(self.window, "set_extract_options", None)
        if anchor is not None and "extract_options" in anchor \
                and callable(set_opts):
            # the project's ticks, not the manufacturer's last ones
            set_opts(anchor.get("extract_options") or {})
        self.window.apply_manufacturer(mfr)
        if anchor is not None:
            App._adopt_project_write(self, folder, anchor)
        # Kick off the runtime-prereq check on a background thread.  The
        # GUI is already showing "[?] name" placeholders; results trickle
        # in via PrereqMsg.
        self._kick_off_prereq_check(mfr)

    # ------------------------------------------------------------------
    # Per-project form fields (PROJECT_FIELDS)
    # ------------------------------------------------------------------
    def _project_var(self, where):
        if "." in where:
            ns, attr = where.split(".", 1)
            service = getattr(self.window, "service", None)
            svc = service(ns) if callable(service) else None
            return getattr(svc, attr, None) if svc is not None else None
        return getattr(self.window, where, None)

    def project_fields_state(self):
        """``{anchor key: value}`` of every :data:`PROJECT_FIELDS` field on
        this window (a field whose tab is missing is left out)."""
        out = {}
        for key, where, kind, _default in PROJECT_FIELDS:
            var = App._project_var(self, where)
            if var is None:
                continue
            try:
                value = var.get()
            except Exception:
                continue
            out[key] = bool(value) if kind == "bool" \
                else str(value or "").strip()
        return out

    def apply_project_fields(self, data, fallback=None):
        """Put every :data:`PROJECT_FIELDS` field on screen from *data* (a
        project's anchor, or the global copy when no project is open).

        A key *data* lacks takes the field's default - the last project's
        value is never left standing.  *fallback* (``{key: value}``) is the
        ONE exception, for the first launch after these fields moved into
        the anchor: the project restored at startup is the one that was open
        at the last quit, so the global copy of a field its anchor has never
        held IS its value.  Never passed on a project switch."""
        from .core.admin import resolve_mapped_drive as _rmd
        data = data if isinstance(data, dict) else {}
        fallback = fallback if isinstance(fallback, dict) else {}
        for key, where, kind, default in PROJECT_FIELDS:
            var = App._project_var(self, where)
            if var is None:
                continue
            if key in data:
                value = data[key]
            elif key in fallback and key not in _ALWAYS_ANCHORED:
                value = fallback[key]
            else:
                value = default
            if kind == "bool":
                value = bool(value)
            else:
                value = str(value or "").strip()
                value = _rmd(value) if value else ""
            try:
                same = var.get() == value
            except Exception:
                same = False
            if not same:
                try:
                    var.set(value)
                except Exception:
                    pass

    def _global_project_fields(self):
        """The global copy of the per-project fields: what was on screen at
        the last settings save, plus the older per-field keys it replaced
        (and the Compare pair from this manufacturer's paths)."""
        settings = getattr(self, "_settings", None) or {}
        out = {k: settings[k] for k in (
            "emulate_card", "emulate_savestates", "emulate_overrides",
            "jjp_emulate_iso", "spike1_emulate_card",
            "bof_emulate_fun", "spooky_emulate_file",
            "pb_emulate_file", "cgc_emulate_file", "pedretti_emulate_file", "pinball2000_emulate_file", "sam_emulate_file") if k in settings}
        mfr = getattr(self, "_current_mfr", None)
        section = (settings.get("manufacturers") or {}).get(
            getattr(mfr, "key", ""), {}) if mfr is not None else {}
        for k in ("compare_a", "compare_b"):
            if k in section:
                out[k] = section[k]
        saved = settings.get("project_fields")
        if isinstance(saved, dict):
            out.update(saved)
        return out

    def save_project_state(self, project_folder):
        """Write everything on screen that belongs to *project_folder* into
        its anchor: the :data:`PROJECT_FIELDS`, the Multi-boot form, the
        Extract options and the Write file name.

        THE OUTGOING PROJECT'S SAVE-POINT, on a quit, a project switch, a
        manufacturer switch and a New project.  Only a folder that already
        IS a project, only when something changed (the anchor's mtime is not
        touched for nothing), and best-effort: a NAS hiccup on the way out of
        a project must not stop what asked.  A capture run writes nothing."""
        if self._capture_run():
            return False
        folder = (project_folder or "").strip()
        if not folder:
            return False
        try:
            from .core import project_file
            if not project_file.has_anchor(folder):
                return False
            updates = dict(App.project_fields_state(self))
            updates["multiboot"] = self.multiboot_state()
            # each read on its own: one tab that cannot answer must not
            # cost the project everything else on screen
            get_opts = getattr(self.window, "get_extract_options", None)
            name_var = getattr(self.window, "write_filename_var", None)
            if App._queue_driving(self):
                name_var = None         # the queue's file name, not the project's
            for key, read in (
                    ("extract_options", get_opts),
                    ("write_filename",
                     (lambda: name_var.get().strip()) if name_var is not None
                     else None)):
                if callable(read):
                    try:
                        updates[key] = read()
                    except Exception:
                        pass
            data = project_file.load_anchor(folder)
            changed = {k: v for k, v in updates.items()
                       if (data.get(k) if k in data else None) != v}
            if changed:
                return project_file.update_anchor(folder, **changed)
        except Exception:
            pass
        return False

    def _adopt_project_write(self, folder, data):
        """The Write tab's file name and build location for *folder*: the
        project's own name (or the default one, when it has none) and its
        own build location (its override, else ``<folder>/build``), never
        the last project's."""
        service = getattr(self.window, "service", None)
        svc = service("write") if callable(service) else None
        adopt = getattr(svc, "adopt_project", None)
        if callable(adopt):
            try:
                adopt(folder, str((data or {}).get("write_filename") or ""))
            except Exception:
                pass

    def _restore_emulate_machine(self):
        """PAD-149: the Emulate tab's machine row - the country the CPU
        board's DIP switches report, and the mains - from the GLOBAL settings,
        whichever project is open.

        Global and only global, unlike the card beside it: the row describes
        the cabinet the user plays on, and a European machine does not turn
        into a US one because another project was opened.  A value this build
        does not offer (a later build's settings, a hand edit) is ignored, so
        the row keeps its default rather than holding a choice it cannot make.
        The allowed values are the Emulate service's (``machine_choices``).
        """
        settings = getattr(self, "_settings", None) or {}
        svc = self.window.service("emulate")
        allowed = getattr(svc, "machine_choices", None)
        if svc is None or allowed is None:
            return
        for key, name in (("emulate_country", "emulate_country_var"),
                          ("emulate_power", "emulate_power_var")):
            var = getattr(self.window, name, None)
            value = settings.get(key)
            if var is not None and value in allowed(key):
                var.set(value)
        # PAD-1487: Hold the ball in the shooter lane; PAD-2547: Rewind
        for key in ("emulate_launch_hold", "emulate_rewind"):
            var = getattr(self.window, key + "_var", None)
            if var is not None and isinstance(settings.get(key), bool):
                var.set(settings[key])

    def _restore_emulate_card(self, project_folder, startup=True):
        """Put the per-project fields (:data:`PROJECT_FIELDS`: the Emulate
        card and its ticks, the JJP ISO, the Spike 1 card, the Compare pair,
        the Partition Explorer's image, the Mod Pack transfer) back for
        *project_folder*, the active project, or "" when the restored folder
        is not one.  The name is the first field it restored.

        A PROJECT'S VALUE WINS ABSOLUTELY, INCLUDING WHEN IT IS EMPTY, and a
        field the project has never written takes its default: falling back
        to the global would put the last project's card on this one, the
        leak this rule exists to prevent.  *startup* (the launch's restore,
        not a switch) lets a field the anchor has never held take its global
        copy once - see :meth:`apply_project_fields`.

        With no project open the global copy is used.  An unreadable or
        half-written anchor on a NAS leaves every field at its default, and
        never fails the startup that asked for it.  The Emulate machine row
        is global and comes back whatever the project."""
        if project_folder:
            from .core import project_file
            try:
                data = project_file.load_anchor(project_folder)
                fallback = App._global_project_fields(self) if startup \
                    else None
            except (OSError, ValueError):
                data, fallback = {}, None
        else:
            data, fallback = App._global_project_fields(self), None
        App.apply_project_fields(self, data, fallback)
        App._restore_emulate_machine(self)

    def multiboot_state(self):
        """The Multi-boot tab's form as a document (the panel's ``state()``),
        or ``{}``.

        Read defensively: this also runs on the way out.  With no Multi-boot
        panel at all, answer what is SAVED (the open project's form, else
        the global one), never {} - an empty answer is written over the
        saved form on the next quit."""
        panel = getattr(self.window, "_multiboot_panel", None)
        if panel is None:
            try:
                folder = self._project_folder() or ""
                from .core import project_file
                if folder and project_file.has_anchor(folder):
                    data = project_file.load_anchor(folder)
                    if "multiboot" in data:
                        return data.get("multiboot") or {}
            except Exception:
                pass
            return self._settings.get("multiboot_state") or {}
        try:
            return panel.state()
        except Exception:
            return {}

    def save_multiboot_state(self, project_folder):
        """Write the Multi-boot tab's form into *project_folder*'s anchor.

        THE OUTGOING PROJECT'S SAVE-POINT.  A quit writes the open
        project's form (_on_close) and so does an extract, a Project ▸ Save
        and a New project - but OPENING another project wrote nothing, and
        that tab is set up over an evening with none of those in it.  So an
        evening of work on project A was still only on screen when project
        B was opened, and the restore then replaced it: A's anchor kept the
        morning's version, and the form still visible belonged to B.

        Only a folder that already IS a project, and only when the form has
        actually changed: this must never be what turns a folder into one,
        and it must not touch the anchor's mtime for a tab nobody opened.
        Best-effort - a NAS hiccup on the way OUT of a project must not
        stop the one being opened.  A capture run writes nothing."""
        if self._capture_run():
            return
        folder = (project_folder or "").strip()
        if not folder:
            return
        try:
            from .core import project_file
            if not project_file.has_anchor(folder):
                return
            multi = self.multiboot_state()
            data = project_file.load_anchor(folder)
            if (data.get("multiboot") or {}) != multi:
                project_file.update_anchor(folder, multiboot=multi)
        except Exception:
            pass

    def restore_multiboot_state(self, project_folder, startup=True):
        """Put the Multi-boot tab back the way it was left.

        *project_folder* is the active project, or "" when the restored
        folder is not one.

        A PROJECT'S VALUE WINS ABSOLUTELY, INCLUDING WHEN IT IS EMPTY —
        ``_restore_emulate_card``'s rule, and the reason switching projects
        cannot leak the last one's state.  The ONE exception is an anchor
        written before this shipped: with no ``multiboot`` key at all there
        is nothing to honour, so the global is used, exactly as the JJP ISO
        and the Spike 1 card do.  An anchor whose ``multiboot`` is present
        but empty means "this project's tab is empty" and is honoured.  A
        MISSING key and an UNREADABLE anchor are different answers and are
        answered differently — only the first one may use the global.

        Best-effort throughout: a half-written anchor on a NAS leaves the
        tab empty, never fails the startup that asked for it.  Nothing here
        runs a tool."""
        panel = getattr(self.window, "_multiboot_panel", None)
        if panel is None:
            return
        doc = None
        if project_folder:
            from .core import project_file
            try:
                data = project_file.load_anchor(project_folder)
            except (OSError, ValueError):
                # An anchor that is THERE but won't parse is not an anchor
                # written before the key existed: a truncated file says
                # nothing at all about this project, so treating it as "old"
                # and reaching for the global would put the LAST project's
                # card and image list on this project's tab — the exact leak
                # the rule above exists to prevent, and worse here than on
                # the Emulate tab because this form is what Build writes to
                # an SD card.  A folder with NO anchor is a different answer:
                # it simply isn't a project, and takes the global the way any
                # plain folder does.
                doc = ({} if project_file.has_anchor(project_folder)
                       else self._settings.get("multiboot_state"))
            else:
                # an anchor written before the form was saved into it takes
                # the global form on the LAUNCH only (the project open at the
                # last quit); on a switch that global is another project's
                doc = data.get("multiboot") if "multiboot" in data \
                    else (self._settings.get("multiboot_state")
                          if startup else {})
        else:
            doc = self._settings.get("multiboot_state")
        try:
            panel.restore_state(doc if isinstance(doc, dict) else {})
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Prerequisite checking
    # ------------------------------------------------------------------

    def _kick_off_prereq_check(self, mfr):
        """Coalesce prereq-check requests, then run the probe worker.

        Several call sites can fire within a single loop tick at startup /
        on an era switch (restore-saved-path → era recheck, plus
        ``_apply_manufacturer``'s own kick).  Running each immediately
        spams the log with duplicate "Checking N prerequisites…" blocks
        and double-launches the probe threads.  Debouncing through a
        short ``after`` window collapses a same-tick burst into one
        check while leaving a user-initiated Re-check (spaced out in
        time) firing normally.

        Captures and tests set PAD_UI_NO_PREREQS=1: no wsl.exe / tool
        probes."""
        if os.environ.get("PAD_UI_NO_PREREQS"):
            return
        if self._prereq_after_id is not None:
            try:
                self.root.after_cancel(self._prereq_after_id)
            except Exception:
                pass
        self._prereq_after_id = self.root.after(
            60, lambda: self._run_prereq_check(mfr))

    def _run_prereq_check(self, mfr):
        """Run every prereq probe in a worker thread; post each result
        through the queue so the GUI updates incrementally.  Also log
        a 'checking...' line + a final summary so the empty log pane
        on app start has SOMETHING useful in it."""
        self._prereq_after_id = None
        if not mfr.prerequisites:
            self.msg_queue.put(LogMsg(
                f"{mfr.display}: no runtime prerequisites to check.", "info"))
            return
        target_key = mfr.key
        target_display = mfr.display
        prereqs = mfr.prerequisites

        self.msg_queue.put(LogMsg(
            f"Checking {len(prereqs)} prerequisite(s) for "
            f"{target_display}...", "info"))

        def _run():
            results = []
            for prereq in prereqs:
                # Bail early if the user switched mfrs mid-check
                if (self._current_mfr is None or
                        self._current_mfr.key != target_key):
                    return
                try:
                    result = check_prerequisite(prereq)
                except Exception as e:  # belt-and-suspenders
                    from .core.prereqs import PrerequisiteResult
                    result = PrerequisiteResult(
                        name=prereq.name, ok=False,
                        message=f"{type(e).__name__}: {e}",
                        reason=prereq.reason,
                        install_hint=prereq.install_hint)
                results.append(result)
                self.msg_queue.put(PrereqMsg(target_key, result))

            # Bail if user switched away while we were probing
            if (self._current_mfr is None or
                    self._current_mfr.key != target_key):
                return

            # WHICH LINUX WAS THAT.  Only when this manufacturer actually
            # probed inside WSL - the VM is then already up, so the line
            # costs one command rather than a cold boot - and after the
            # probes for the same reason.  Every WSL ticket this project has
            # triaged arrived without it (PAD-73 asked for `wsl -l -v` and
            # never got an answer across four more tickets), so it goes in
            # the log the user pastes rather than staying a question in the
            # first reply.
            if any(probes_wsl(p) for p in prereqs):
                try:
                    from .core import runtime as _rt, wsl_up
                    if not wsl_up.distro_running(_rt.wsl_distro()):
                        # the probes answered from memory (PAD-1457): the
                        # line would cost the cold boot this rule avoids
                        raise RuntimeError("WSL is not running")
                    from .core.prereqs import wsl_release_lines
                    for i, line in enumerate(wsl_release_lines()):
                        self.msg_queue.put(
                            LogMsg(line, "info" if i == 0 else "warning"))
                except Exception:       # noqa: BLE001 - a diagnostic only
                    pass

            missing = [r for r in results if not r.ok]
            # What Install Missing on a Mac reads (core.mac_install): the
            # rows that failed, so it installs those and nothing else.
            self._prereq_results = {r.name: r for r in results}
            if not missing:
                self.msg_queue.put(LogMsg(
                    f"All prerequisites OK for {target_display}. "
                    f"Ready to extract / write.", "success"))
            else:
                names = ", ".join(r.name for r in missing)
                self.msg_queue.put(LogMsg(
                    f"Missing prerequisite(s) for {target_display}: "
                    f"{names}.", "error"))
                for r in missing:
                    # The probe's own message goes in the log, not just the
                    # hover tooltip: a user reporting "it says WSL2 is
                    # missing" pastes the LOG, and the one line saying
                    # WHICH way it failed was the one line missing from it
                    # (PAD-73).  Cheap here, and it is what the reply is
                    # written from.
                    detail = (f"  [x] {r.name}: {r.reason}"
                              + (f" — problem: {r.message}"
                                 if r.message else "")
                              + (f" — fix: {r.install_hint}"
                                 if r.install_hint else ""))
                    self.msg_queue.put(LogMsg(detail, "error"))
                self.msg_queue.put(LogMsg(
                    "Click 'Install Missing' above the tabs to install "
                    "everything that's missing.", "info"))

        threading.Thread(target=_run, daemon=True).start()

    def _recheck_prereqs(self):
        if self._current_mfr is not None:
            # Reset the indicators back to "[?]" before re-running so
            # the user sees the check actually happen.
            self.window.reset_prereqs(self._current_mfr.prerequisites)
            self._kick_off_prereq_check(self._current_mfr)

    def _launch_install_prereqs(self):
        """Spawn install_prerequisites.ps1 in an elevated PowerShell."""
        if sys.platform == "darwin":
            if self._install_prereqs_darwin():
                return
            messagebox.showinfo(
                "Install Prerequisites",
                "The auto-installer is Windows/Linux-only.\n\n"
                "On macOS, Spooky/JJP Clonezilla flows and the Spike 2 "
                "emulator use Docker Desktop "
                "(install from https://www.docker.com/products/docker-desktop/) "
                "and gpg/ffmpeg from Homebrew (`brew install gnupg ffmpeg`).\n\n"
                "For the emulator you do not need to install Docker by hand "
                "at all: open the Emulate tab and press “Set up emulator…”, "
                "which installs a container engine with Homebrew or MacPorts "
                "and starts it. That is also the answer when Docker Desktop "
                "will not install on your macOS version.\n\n"
                "Docker is a macOS-only requirement: emulation runs through "
                "WSL on Windows and natively on Linux.")
            return

        if sys.platform.startswith("linux"):
            script = self._find_prereqs_script_linux()
            if not script:
                messagebox.showerror(
                    "Install Prerequisites",
                    "Could not locate install_prerequisites_linux.sh.\n\n"
                    "If you're running from source, the script lives at "
                    "installer/install_prerequisites_linux.sh.")
                return
            # Launch the bash installer in a terminal so the user can
            # interact with the manufacturer picker and answer the sudo
            # prompt.  Try a few common terminal emulators.
            import shutil, subprocess
            for term, args in (
                ("x-terminal-emulator", ["-e"]),
                ("gnome-terminal",       ["--"]),
                ("konsole",              ["-e"]),
                ("xterm",                ["-e"]),
            ):
                if shutil.which(term):
                    subprocess.Popen([term, *args, "bash", script])
                    return
            messagebox.showinfo(
                "Install Prerequisites",
                f"No terminal emulator found.  Run manually:\n\n"
                f"  bash {script}")
            return

        script = self._find_prereqs_script()
        if not script:
            messagebox.showerror(
                "Install Prerequisites",
                "Could not locate install_prerequisites.ps1.\n\n"
                "If you're running from source, the script lives at "
                "installer/install_prerequisites.ps1.")
            return

        # A worker thread: the route is decided by asking wsl.exe, which
        # must never wait on the interface thread; ShellExecuteEx then waits
        # for the UAC answer, and the started-check out its grace period.
        threading.Thread(target=self._install_prereqs_win_route,
                         args=(script,), daemon=True).start()

    def _install_prereqs_win_route(self, script):
        """Install Missing on Windows: the ONE step this PC is missing
        (PAD-1103, core.prereq_launch.pick_route) - WSL2 alone, the app's
        own Linux, or the full prerequisite installer as before."""
        from .core import prereq_launch
        try:
            route, rows, state = self._install_route_win()
        except Exception:                               # noqa: BLE001
            route, rows, state = prereq_launch.ROUTE_SCRIPT, [], ""
        if route == prereq_launch.ROUTE_SCRIPT:
            self._run_install_prereqs_win(script)
            return
        self.msg_queue.put(UiCallMsg(
            lambda: self._offer_install_route_win(route, rows, state,
                                                  script)))

    def _install_route_win(self):
        """(route, names of the missing WSL-side rows, runtime state).
        Asks wsl.exe: worker thread only."""
        from .core import prereq_launch, prereqs, runtime
        results = getattr(self, "_prereq_results", None) or {}
        mfr = self._current_mfr
        rows = [p.name for p in tuple(getattr(mfr, "prerequisites", ())
                                      or ())
                if p.name in results and not results[p.name].ok
                and prereqs.probes_wsl(p)]
        from .core import wsl_rescue
        if not rows and not wsl_rescue.failed_recently():
            return prereq_launch.ROUTE_SCRIPT, rows, ""
        self._install_vm_off = prereqs._vm_platform_off()
        self._install_hypervisor_off = prereqs._hypervisor_off()
        self._install_hypervisor_tried = (
            prereqs._wsl_restart_done_for() == "hypervisor")
        restart = self._wsl_restart_needed(prereqs)
        if restart is not None:
            self._install_restart = restart
            return prereq_launch.ROUTE_RESTART, rows, ""
        if not rows:
            return prereq_launch.ROUTE_SCRIPT, rows, ""
        state = runtime.status(refresh=True)[0]
        route = prereq_launch.pick_route(
            True, prereqs._wsl_status_ok(), state,
            restart_pending=prereqs._wsl_restart_pending(),
            vm_off=self._install_vm_off,
            hypervisor_off=self._install_hypervisor_off)
        return route, rows, state

    def _wsl_restart_needed(self, prereqs):
        """(kind, distro, detail) when WSL is installed but the Linux the
        app uses does not start (PAD-1966): kind "stuck" is WSL itself not
        answering, "broken" is that Linux failing to start.  None
        when a restart is not the step.  Asks wsl.exe: worker thread only."""
        from .core import runtime, wsl_rescue
        # None from wsl --status is no answer in time: not "no WSL", and
        # quite likely the very stuck WSL this is looking for
        if (self._install_vm_off or self._install_hypervisor_off
                or prereqs._wsl_status_ok() is False):
            return None
        # the Linux the app's commands run in: its own, else the default
        distro = runtime.wsl_distro()
        kind, detail = wsl_rescue.probe(distro)
        if kind == "ok":
            # an Extract's failure is gone (WSL came back by itself)
            wsl_rescue.remember_failure(False)
        if kind == "stuck":
            return kind, distro, wsl_rescue.stuck_reason(detail) or detail
        if kind == "broken" and (distro or wsl_rescue.restart_can_help(detail)):
            return kind, distro, wsl_rescue.first_line(detail)
        return None

    def _restart_wsl_from_prereqs(self, kind, distro, why=""):
        """Restart WSL, then check the Linux starts again; worker thread.
        Only an app Linux that still will not start is offered a reinstall,
        since that deletes what is inside it.  *why*: what the start failed
        with (core/wsl_rescue.restart_and_check)."""
        from .core import prereq_launch, wsl_rescue, wslconfig

        def say(line, tag="info"):
            self.msg_queue.put(LogMsg("[prerequisites] %s" % line, tag))

        say("restarting WSL...")
        name = distro or "WSL's Linux"
        after, detail, restarted = wsl_rescue.restart_and_check(distro, say=say, why=why)
        if after == "ok":
            say("WSL restarted and %s starts again; checking again." % name,
                "success")
        elif after == "broken" and distro:
            say("WSL restarted, but %s still does not start (%s)."
                % (name, detail), "error")
            self.msg_queue.put(UiCallMsg(
                lambda: self._install_runtime_from_prereqs(repair=True)))
            return
        elif wsl_rescue.no_room(detail) and not wsl_rescue.no_room(why) and wslconfig.can_lower():
            # the Yes was to a restart, not to fewer cores: ask for those
            say("WSL restarted, but Windows has no room in memory for it.", "error")
            self._install_restart = (after, distro, wsl_rescue.stuck_reason(detail))
            self.msg_queue.put(UiCallMsg(
                lambda: self._offer_install_route_win(prereq_launch.ROUTE_RESTART, [], "", None)))
            return
        elif restarted:
            say("WSL restarted, but %s still does not start. Restart "
                "Windows (Restart, not Shut down), then click Re-check."
                % name, "error")
        else:
            say("WSL could not be restarted. Restart Windows (Restart, not "
                "Shut down), then click Re-check.", "error")
        self.msg_queue.put(UiCallMsg(self._recheck_prereqs))

    def _offer_install_route_win(self, route, rows, state, script):
        """Ask before the route's step; UI thread."""
        from .core import prereq_launch, runtime
        title = "Install Prerequisites"
        if route == prereq_launch.ROUTE_RESTART:
            kind, distro, detail = self._install_restart
            if messagebox.askyesno("Restart WSL", prereq_launch.restart_text(
                    rows, kind == "stuck", distro, detail)):
                threading.Thread(target=self._restart_wsl_from_prereqs,
                                 args=(kind, distro, detail), daemon=True).start()
            return
        if route == prereq_launch.ROUTE_WSL:
            # the worker's answer: sc.exe is never asked on the UI thread
            if messagebox.askyesno(title, prereq_launch.wsl_setup_text(
                    rows, vm_off=getattr(self, "_install_vm_off", False),
                    hypervisor_off=getattr(
                        self, "_install_hypervisor_off", False),
                    tried=getattr(self, "_install_hypervisor_tried", False),
                    has_linux=state == "ready")):
                threading.Thread(target=self._run_install_prereqs_win,
                                 args=(script, True), daemon=True).start()
            return
        answer = messagebox.askyesnocancel(title, prereq_launch.runtime_text(
            rows, round(runtime.IMAGE.size / 1e6), stale=state == "stale"))
        if answer is None:
            return
        if answer is False:
            threading.Thread(target=self._run_install_prereqs_win,
                             args=(script,), daemon=True).start()
            return
        self._install_runtime_from_prereqs()

    def _install_runtime_from_prereqs(self, repair=False):
        """The app's own Linux, installed from Install Missing: a banner with
        the download's progress, the log for the words, then a re-check so
        the strip turns green on its own.  *repair*: it is installed but does
        not start even after a WSL restart, so it is replaced (with consent)."""
        from .core import runtime
        from .webui import runtime_prompt
        banner = getattr(self.window, "set_banner", None)
        last = {"pct": None}

        def show(pct):
            if banner is None:
                return
            self.msg_queue.put(UiCallMsg(lambda: banner("runtime_install", {
                "kind": "info",
                "text": "Installing the app's own Linux (%s)... The log "
                        "below says what it is doing." % runtime.IMAGE.version,
                "progress": pct, "dismiss": False})))

        def progress(done, total=None):
            # the download's (bytes done, total); the import after it has no
            # percent, so a finished download turns the bar into a spinner
            if not total:
                return
            pct = int(done * 100 / total)
            if pct >= 100:
                pct = -1
            if pct != last["pct"]:
                last["pct"] = pct
                show(pct)

        def say(line):
            self.msg_queue.put(LogMsg("[prerequisites] %s" % line, "info"))

        def ask():
            box = {}
            done = threading.Event()

            def _q():
                try:
                    box["yes"] = runtime_prompt.ask_before_replacing(
                        broken=repair)
                finally:
                    done.set()
            self.msg_queue.put(UiCallMsg(_q))
            done.wait()
            return bool(box.get("yes"))

        def blocked(exc):
            # runtime_prompt.offer_from_file installs on the calling thread,
            # so the same question is asked on the UI thread and the install
            # (a 1 GB import) goes to a worker, as on the Emulate tab
            from .webui.emulate_rig import from_file_question
            title, message, pick_title, filename = from_file_question(exc)

            def _q():
                if not messagebox.askyesno(title, message):
                    return
                path = filedialog.askopenfilename(title=pick_title,
                                                  initialfile=filename)
                if not path:
                    return

                def _from_file():
                    try:
                        replace = (ask() if runtime.status()[0] != "absent"
                                   else False)
                        runtime.install(log=say, source=path,
                                        replace=replace)
                    except Exception as e:              # noqa: BLE001
                        say(str(e))
                    finally:
                        runtime.invalidate()
                        self.msg_queue.put(UiCallMsg(self._recheck_prereqs))
                threading.Thread(target=_from_file, daemon=True).start()
            self.msg_queue.put(UiCallMsg(_q))

        def work():
            show(-1)
            state = None
            try:
                state = runtime_prompt.ensure(say=say, progress=progress,
                                              ask=ask, on_blocked=blocked,
                                              force=repair)
            except Exception as exc:                    # noqa: BLE001
                say(str(exc))
            finally:
                runtime.invalidate()
                if banner is not None:
                    self.msg_queue.put(UiCallMsg(
                        lambda: banner("runtime_install", None)))
            if state == "ready":
                self.msg_queue.put(LogMsg(
                    "[prerequisites] the app's own Linux is installed; "
                    "checking again.", "success"))
            else:
                self.msg_queue.put(LogMsg(
                    "[prerequisites] the app's own Linux did not install; "
                    "the lines above say why.", "error"))
            self.msg_queue.put(UiCallMsg(self._recheck_prereqs))

        threading.Thread(target=work, daemon=True).start()

    def _run_install_prereqs_win(self, script, wsl_only=False):
        """Run install_prerequisites.ps1 in an elevated PowerShell (it needs
        admin for winget install + wsl --install) and say so when that
        window never starts the script (PAD-327: a blank window on hotel
        Wi-Fi, and the app said nothing).  ``wsl_only``: its -WslOnly mode,
        which switches WSL2 on and installs no distro (PAD-1103)."""
        from .core import prereq_launch
        marker = prereq_launch.new_marker_path()
        try:
            console = prereq_launch.ElevatedConsole(
                prereq_launch.installer_args(script, marker,
                                             wsl_only=wsl_only),
                cwd=os.path.dirname(script))
        except Exception:
            console = None
        if console is None or (console.error and not console.declined):
            # The route this used before PAD-327, for anything that stops
            # ShellExecuteEx itself.
            import subprocess
            subprocess.Popen([
                "powershell", "-NoProfile", "-Command",
                f"Start-Process powershell -Verb RunAs -ArgumentList "
                f"'-NoProfile -ExecutionPolicy Bypass -File \"{script}\""
                f"{' -WslOnly' if wsl_only else ''}'",
            ])
            return
        if console.declined:
            return
        try:
            stuck = prereq_launch.watch_started(marker, console.running)
        finally:
            console.close()
            prereq_launch.remove_marker(marker)
        if stuck:
            self.msg_queue.put(LogMsg(
                "[prerequisites] the installer's PowerShell window has not "
                "started the installer after %d s."
                % prereq_launch.STARTED_GRACE_S, "warning"))
            self.msg_queue.put(UiCallMsg(
                lambda: messagebox.showwarning(
                    "Install Prerequisites",
                    prereq_launch.NOT_STARTED_TEXT)))

    def _install_prereqs_darwin(self):
        """Install Missing on a Mac: install the missing host tools with the
        package manager this Mac already has, here, in this window.

        NOBODY IS SENT TO A TERMINAL - the Emulate tab's "Set up emulator…"
        rule (David, 2026-08-19).  True when the strip's missing rows were
        something this can install (or nothing is missing); False hands the
        caller its old advice box, which still covers Docker.
        """
        from .core import mac_install
        results = getattr(self, "_prereq_results", None) or {}
        mfr = self._current_mfr
        prereqs = tuple(getattr(mfr, "prerequisites", ()) or ())
        missing = [p for p in prereqs
                   if p.name in results and not results[p.name].ok]
        if prereqs and results and not missing:
            messagebox.showinfo(
                "Install Prerequisites",
                "Nothing is missing for %s." % mfr.display)
            return True
        # plan_for checks a MacPorts BEFORE anything is promised: cooltoy's
        # refused every command after a macOS upgrade, and the app asked
        # for his password first and then only logged the refusal
        # (PAD-221).
        plan = mac_install.plan_for(missing)
        if plan is None:
            return False
        if plan.get("blocked"):
            self.window.append_log(
                "[prerequisites] %s" % plan["blocked"], "error")
            messagebox.showerror(
                "Install Prerequisites",
                plan["blocked"] + "\n\nInstall Missing cannot use it until "
                "that is repaired. A Mac with Homebrew is installed with "
                "Homebrew instead.")
            return True
        if not messagebox.askyesno(
                "Install Prerequisites",
                "This will:\n\n"
                + "\n\n".join("  •  " + s for s in plan["steps"])
                + "\n\nIt runs here, in this window, and you can watch it "
                  "in the log below. Nothing is removed.\n\nGo ahead?"):
            return True
        self.window.append_log(
            "[prerequisites] installing %s with %s: %s"
            % (plan["label"], plan["manager"],
               mac_install.plan_command_line(plan)),
            "info")

        def _run():
            lines = []

            def _log(line):
                lines.append(line)
                self.msg_queue.put(LogMsg("[prerequisites] " + line, "info"))

            ok = mac_install.run_plan(plan, _log)
            self.msg_queue.put(LogMsg(
                "[prerequisites] %s installed; checking again."
                % plan["label"] if ok else
                "[prerequisites] the install did not finish; the lines "
                "above say why.", "success" if ok else "error"))
            if not ok:
                # The reason in a box, not only in the log: a failed run
                # under a password dialog read as "it errors and does
                # nothing" (PAD-221).
                why = "\n".join(mac_install.failure_lines(lines))
                text = ("%s did not install.\n\n%s said:\n\n%s\n\nThe log "
                        "below has every line it printed."
                        % (plan["label"], plan["manager"],
                           why or "nothing (exit code only)"))
                self.msg_queue.put(UiCallMsg(
                    lambda: messagebox.showerror("Install Prerequisites",
                                                 text)))
            self.msg_queue.put(UiCallMsg(self._recheck_prereqs))

        threading.Thread(target=_run, daemon=True).start()
        return True

    @staticmethod
    def _find_prereqs_script():
        # core dir = pinball_decryptor/, app installed to {InstallDir}\
        pkg_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(pkg_dir, "..", "install_prerequisites.ps1"),  # installed
            os.path.join(pkg_dir, "..", "installer", "install_prerequisites.ps1"),  # source
        ]
        for c in candidates:
            if os.path.isfile(c):
                return os.path.abspath(c)
        return None

    @staticmethod
    def _find_prereqs_script_linux():
        pkg_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(pkg_dir, "..", "install_prerequisites_linux.sh"),
            os.path.join(pkg_dir, "..", "installer", "install_prerequisites_linux.sh"),
        ]
        for c in candidates:
            if os.path.isfile(c):
                return os.path.abspath(c)
        return None

    def _manufacturers_section(self):
        return self._settings.setdefault("manufacturers", {})

    def _load_manufacturer_paths(self, key):
        # Saved paths go through resolve_mapped_drive: a path saved as
        # "W:\…" in a normal session stops resolving when the app is later
        # run elevated (drive mappings are per logon session — a tester),
        # so restore its UNC equivalent instead of a dead letter.
        from .core.admin import resolve_mapped_drive as _rmd
        section = self._manufacturers_section().get(key, {})
        # Batch 19 field collapse: the Extract tab's Input mirrors onto the
        # Write Original, and its Project Folder mirrors onto the shared
        # assets var — so only the two source-of-truth fields are restored.
        # Legacy divergent settings: the folder the tabs were ACTUALLY using
        # (write_assets) wins as the project folder; a saved custom
        # write_output is restored over the derived <project>/build so
        # existing setups keep building to yesterday's location.
        self.window.extract_input_var.set(
            _rmd(section.get("extract_input", "")
                 or section.get("write_original", "")))
        folder = (section.get("write_assets", "")
                  or section.get("extract_output", ""))
        self.window.extract_output_var.set(_rmd(folder))
        saved_out = section.get("write_output", "")
        if saved_out:
            self.window.write_output_var.set(_rmd(saved_out))
        # The Compare tab's two pickers, so a compare pair survives a
        # restart like every other path on this screen.
        self.window.compare_a_var.set(_rmd(section.get("compare_a", "")))
        self.window.compare_b_var.set(_rmd(section.get("compare_b", "")))
        # Extract-tab checkbox state (auto-name / categories / JJP filters) —
        # per manufacturer, so the ticks stick across sessions (a tester).
        # apply_manufacturer() re-applies this after it rebuilds the dynamic
        # category checkboxes; setting it here covers the rest of the vars.
        self.window.set_extract_options(section.get("extract_options", {}))
        # This manufacturer's recent-paths lists back the path boxes'
        # dropdown history.  Stored in a top-level settings section (NOT
        # inside the manufacturers section, which _save_manufacturer_paths
        # rewrites wholesale).
        self.window.set_path_history(
            self._settings.get("path_history", {}).get(key, {}))

    # Dropdown history keeps this many recent paths per field (a tester
    # suggested "maybe last 6 files").
    _PATH_HISTORY_MAX = 6

    def _record_path_history(self, **field_paths):
        """Push the paths a run actually used onto the per-manufacturer
        recent-paths lists (most recent first, deduped, capped).  Recorded
        at run start — after validation — so only real, usable paths enter
        the history.  Persistence rides on the caller's _save_settings()."""
        if self._current_mfr is None:
            return
        hist = self._settings.setdefault("path_history", {}).setdefault(
            self._current_mfr.key, {})
        for field, path in field_paths.items():
            path = (path or "").strip()
            if not path:
                continue
            keep = [p for p in hist.get(field, [])
                    if os.path.normcase(p) != os.path.normcase(path)]
            hist[field] = [path] + keep[:self._PATH_HISTORY_MAX - 1]
        self.window.set_path_history(hist)

    def _on_partition_image_opened(self, path):
        """A card image the Partition Explorer actually opened joins the
        field's recent-paths dropdown (a tester: the same "last 5" memory
        as the Extract screen).  Saved immediately — this isn't tied to a
        run, so there's no later _save_settings() to ride on."""
        self._record_path_history(partition_image=path)
        self._save_settings()

    def _on_compare_run(self, path_a, path_b):
        """A starting Compare run: both images join their fields' recent-paths
        dropdowns and the pair is persisted (same immediate-save reasoning as
        the Partition Explorer above)."""
        self._record_path_history(compare_a=path_a, compare_b=path_b)
        if self._current_mfr is not None:
            self._save_manufacturer_paths(self._current_mfr.key)
        self._save_settings()

    def _save_manufacturer_paths(self, key):
        # Don't clobber a manufacturer's previously-saved input path with a
        # cross-manufacturer path that happens to be in the field right now
        # (e.g. user on PB browsed to a Spooky .pkg and then switches mfrs).
        # Folder paths and the write-output dir aren't run through detect()
        # — they aren't manufacturer-specific.
        section = self._manufacturers_section()
        existing = section.get(key, {})
        mfr = get_manufacturer(key)

        def _safe_input_path(current_var, prev_saved):
            current = current_var.strip()
            if not current or mfr is None:
                return current
            try:
                if mfr.detect(current):
                    return current
            except Exception:
                pass
            return prev_saved  # cross-mfr path — keep what we had

        def _compare_path(current_var, prev_saved):
            # The Compare pair may be two extract folders (PAD-442): a
            # folder is nobody's card image, so detect() can't vouch for it.
            current = current_var.strip()
            if current and os.path.isdir(current):
                return current
            return _safe_input_path(current, prev_saved)

        section[key] = {
            "extract_input": _safe_input_path(
                self.window.extract_input_var.get(),
                existing.get("extract_input", "")),
            "extract_output": self.window.extract_output_var.get().strip(),
            "write_original": _safe_input_path(
                self.window.write_upd_var.get(),
                existing.get("write_original", "")),
            "write_assets": self.window.write_assets_var.get().strip(),
            "write_output": self.window.write_output_var.get().strip(),
            "compare_a": _compare_path(
                self.window.compare_a_var.get(),
                existing.get("compare_a", "")),
            "compare_b": _compare_path(
                self.window.compare_b_var.get(),
                existing.get("compare_b", "")),
            "extract_options": self.window.get_extract_options(),
        }

    # ------------------------------------------------------------------
    # Callback helpers
    # ------------------------------------------------------------------

    def _make_callbacks(self):
        log_cb = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        phase_cb = lambda i: self.msg_queue.put(PhaseMsg(i))
        progress_cb = lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d))
        done_cb = lambda s, m: self.msg_queue.put(DoneMsg(s, m))
        return log_cb, phase_cb, progress_cb, done_cb

    def _post_log_line(self, key, text, level="info"):
        """Thread-safe poster for an in-place keyed log line (live per-sound
        decode progress).  Set on extract pipelines via ``set_log_line_cb``."""
        self.msg_queue.put(LogLineMsg(key, text, level))

    def _post_step(self, no, of, label, pct):
        """Thread-safe poster for the step a run is in (core/progress_plan.py; set on pipelines via
        ``set_step_cb`` by :meth:`_wire_pipeline`)."""
        self.msg_queue.put(StepMsg(no, of, label, pct))

    def _post_card(self, card):
        """Thread-safe poster for the picture of the card a run fills in (core/card_map.py)."""
        self.msg_queue.put(CardMsg(card))

    def _wire_pipeline(self, pipeline):
        """The optional hooks a BasePipeline takes (non-BasePipeline plugins, e.g. JJP, lack them)."""
        if hasattr(pipeline, "set_log_line_cb"):
            pipeline.set_log_line_cb(self._post_log_line)
        if hasattr(pipeline, "set_step_cb"):
            pipeline.set_step_cb(self._post_step)
        if hasattr(pipeline, "set_card_cb"):
            pipeline.set_card_cb(self._post_card)

    # -- a running Extract the tabs can already use (PAD-2280) ----------
    def _extract_feed(self, folder, done_cb, restore=None):
        """``(feed, done_cb)`` for an Extract into *folder*: the live record
        the Replace tabs list from while it runs.  The record closes as soon
        as the pipeline is done, before a chained Auto-name renames files.
        A run that brings a project's own edits back gets none: its tabs
        open when the edits are in place."""
        self._feed = None
        if restore or getattr(self, "_pending_post_hydrate", None):
            return None, done_cb
        from .core.extract_feed import ExtractFeed

        def changed(feed, fresh):
            self.msg_queue.put(UiCallMsg(
                lambda: self.window.on_extract_progress(feed, fresh)))

        feed = ExtractFeed(folder, listener=changed)

        def done(success, *args, **kwargs):
            feed.finish(bool(success))
            done_cb(success, *args, **kwargs)
        self._feed = feed
        return feed, done

    @staticmethod
    def _give_feed(pipeline, feed):
        if feed is not None and hasattr(pipeline, "set_feed"):
            pipeline.set_feed(feed)

    def _needs_whole_extract(self, action):
        """*action* as the window calls it: refused while an Extract runs."""
        def guarded(*args, **kwargs):
            if self._extract_in_the_way():
                return None
            return action(*args, **kwargs)
        return guarded

    def _extract_in_the_way(self, folder=None):
        """True, after saying so, when an Extract is running or (with
        *folder*) the last one into that folder did not finish."""
        from .core import extract_feed
        if (self.window._run_mode == "extract"
                or folder and extract_feed.active_feed(folder)):
            messagebox.showinfo(
                "Still extracting",
                "The Extract is still running. Try again when it has "
                "finished.\n\nYou can keep choosing replacements while it "
                "runs.")
            return True
        if folder and extract_feed.is_incomplete(folder):
            messagebox.showinfo(
                "The Extract did not finish",
                "The last Extract into this folder was stopped before the "
                "end, so some of the card's files are missing. Extract the "
                "card again first.\n\nThe replacements you chose are kept.")
            return True
        return False

    # ------------------------------------------------------------------
    # Extract
    # ------------------------------------------------------------------

    def _start_extract(self):
        # Direct-SSD branch: when the source radio is on "ssd",
        # ``in_path`` is a physical-device path (e.g.
        # ``\\.\PHYSICALDRIVE3``), not a file.  Dispatch to the
        # manufacturer's Direct-SSD factory instead.  Plugins
        # without ``capabilities.direct_ssd`` never see this path
        # (the radio frame is hidden for them).
        if (self._current_mfr is not None
                and self._current_mfr.capabilities.direct_ssd
                and getattr(self.window, "extract_input_source_var", None)
                is not None
                and self.window.extract_input_source_var.get() == "ssd"):
            self._start_direct_ssd_extract()
            return

        in_path = self.window.extract_input_var.get().strip()
        output_path = self.window.extract_output_var.get().strip()
        # Normalize to native separators so a hand-typed or mixed path (e.g.
        # "c:\folder/decrypt_1") displays and propagates consistently to the
        # Replace tabs' assets folder below.  Re-setting the input var also
        # re-fires the "Detected: …" badge — if the file was still mid-copy
        # when it was first picked, the stale "Not recognised" heals here.
        if in_path:
            in_path = os.path.normpath(in_path)
            self.window.extract_input_var.set(in_path)
        if output_path:
            output_path = os.path.normpath(output_path)
            self.window.extract_output_var.set(output_path)

        if not in_path:
            messagebox.showwarning("Missing Input", "Please select an input file.")
            return
        if not os.path.isfile(in_path):
            messagebox.showerror("File Not Found", f"File not found:\n{in_path}")
            return
        if not output_path:
            messagebox.showwarning("Missing Input",
                "Please select an output folder.")
            return

        # What this card really is, before any of the work (PAD-122): a
        # multi-boot card extracts as its FIRST image only.
        if not self._source_note_accepted(in_path):
            return

        # Batch 19: extracting into an ARCHIVED project is the hydrate —
        # edited files step aside into .hydrate/ so the re-extract can't
        # touch them, and the done-handler moves them back over the fresh
        # content.  Skips the overwrite confirm (refilling is the point).
        from .core import project_file, project_ops
        hydrating = False
        if project_file.has_anchor(output_path):
            try:
                hydrating = bool(project_file.load_anchor(
                    output_path).get("archived"))
            except (OSError, ValueError):
                hydrating = False

        if not hydrating and self._extract_overwrite_risk(output_path):
            # icon: a question mark undersells "your edits get clobbered"
            # (a tester) — this is a warning-grade confirm.
            if not messagebox.askyesno(
                "Output Folder Not Empty",
                "The output folder already contains files this extract "
                "would overwrite.\n\nContinue?",
                icon="warning",
            ):
                return

        # Simon (2026-12-04): a card PAD wrote can carry the project it was built from (project_on_card): restore
        # it, or extract the card as it is
        self._carried_asked = hydrating
        restore = {} if hydrating else self._card_project_restore(in_path)
        if restore is None:
            return

        if hydrating:
            try:
                aside = project_ops.pre_hydrate(output_path)
                self._pending_post_hydrate = output_path
                self.window.append_log(
                    "Hydrating archived project: %d edited file(s) set "
                    "aside; they'll be restored over the fresh extraction."
                    % aside, "info")
            except OSError as e:
                messagebox.showerror(
                    "Hydrate", "Couldn't set the project's edited files "
                    "aside:\n%s" % e)
                return

        self._record_path_history(extract_input=in_path,
                                  extract_output=output_path)
        # An extract writes state into the folder — that's the moment a
        # folder becomes a project (batch 19 materialization rule; same as
        # the sidecars we already drop silently).  Best-effort by design.
        # The extract creates the output folder anyway; creating it now
        # means a hand-typed brand-new folder anchors (and titles) like an
        # existing one — _materialize_anchor refuses folders that aren't
        # there yet, which left the new project out of the title bar and
        # the registry until the next explicit Save (a tester).
        try:
            os.makedirs(output_path, exist_ok=True)
        except OSError:
            pass
        self._materialize_anchor(output_path)
        self._save_settings()

        # Point the shared assets folder at this extract's output dir so the
        # Replace Audio/Video/Image, Write, and Mod Pack tabs default to what we
        # just extracted (extract-then-edit is the common flow — the user
        # shouldn't have to re-pick the same folder).
        self.window.write_assets_var.set(output_path)
        # The Write tab's "Original" file is the same file you extracted from —
        # both pickers share the plugin's input filetypes, and Write rebuilds a
        # copy of that original (Stern's card .img/.raw, JJP's .iso/.upd, etc.).
        # Default it to this extract's input so the user doesn't re-pick it.  A
        # fresh extract means a fresh workflow, so overwrite any prior value.
        # A restored project's Original is the card it was built from (rebuilt, or the official image picked)
        original = restore.get("stock") or restore.get("original_out") or in_path
        if self._current_mfr.capabilities.write:
            self.window.write_upd_var.set(original)

        if not App._keep_first(self, output_path):
            return
        self._active_mode = "extract"
        self._cancel_requested = False
        self._last_extract_io = (original, output_path)
        self.window.set_running(True, mode="extract")
        # A prior run's chained Auto-transcribe / Music-ID may have left the
        # phase row showing THEIR step list; restore the standard Extract tuple
        # before resetting it for this run.
        self.window._refresh_extract_phases()
        self.window.reset_steps(mode="extract")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        feed = None

        # Williams-only branch: two independent toggles drive which
        # half(s) of the extract run.
        #   * static_extract_var (default ON):  basic asset extract
        #   * capture_mode_var   (default OFF): PinMAME runtime capture
        # Four combinations are valid; "neither" we reject with a
        # message rather than silently no-op.
        has_capture_caps = self._current_mfr.capabilities.capture
        run_static = (
            not has_capture_caps
            or getattr(self.window, "static_extract_var", None) is None
            or self.window.static_extract_var.get())
        run_capture = (
            has_capture_caps
            and getattr(self.window, "capture_mode_var", None) is not None
            and self.window.capture_mode_var.get())
        if has_capture_caps and not run_static and not run_capture:
            messagebox.showwarning(
                "Nothing to do",
                "Tick at least one extract option:\n"
                "  • Basic extract (raw ROM assets), and/or\n"
                "  • Use PinMAME runtime capture")
            self._active_mode = None
            self.window.set_running(False, mode="extract")
            return

        if run_capture:
            try:
                duration = float(self.window.capture_duration_var.get())
            except (TypeError, ValueError):
                duration = 180.0
            frame_cb = getattr(self.window, "on_dmd_frame", None)
            if frame_cb is not None and hasattr(
                    self.window, "reset_dmd_preview"):
                self.window.reset_dmd_preview()
            capture_ready_cb = getattr(
                self.window, "on_capture_ready", None)
            feed, done_cb = self._extract_feed(output_path, done_cb, restore)
            self.pipeline = self._current_mfr.make_capture_pipeline(
                in_path, output_path,
                log_cb, phase_cb, progress_cb, done_cb,
                duration_seconds=duration,
                simulate_gameplay=(
                    self.window.capture_gameplay_var.get()
                    if hasattr(self.window, "capture_gameplay_var")
                    else True),
                frame_cb=frame_cb,
                capture_ready_cb=capture_ready_cb,
                also_run_static=run_static,
            )
        else:
            # No capture — pure basic-extract path (the same one all
            # other plugins always use).
            # If the transcribe checkbox is on (CGC-only currently),
            # wrap done_cb so a successful Extract chains into the
            # transcribe pipeline against the just-written output dir.
            # Compose the post-extract chain inner-first: music-ID runs AFTER
            # transcribe, so wrap music-ID (inner) then transcribe (outer).
            # Each wrap is a no-op when its checkbox is off.
            chained_done_cb = self._maybe_wrap_done_for_music_id(
                done_cb, output_path)
            chained_done_cb = self._maybe_wrap_done_for_transcribe(
                chained_done_cb, output_path)
            feed, chained_done_cb = self._extract_feed(
                output_path, chained_done_cb, restore)
            again = {}
            chained_done_cb = self._wrap_done_for_carried(
                chained_done_cb, in_path, output_path, restore, again)
            extra_kwargs = self._collect_asset_filter_kwargs()
            extra_kwargs.update(self._collect_extract_category_kwargs())
            extra_kwargs.update(self._collect_duration_names_kwargs())
            if getattr(
                    self._current_mfr.capabilities, "decode_dmd", False):
                extra_kwargs["decode_dmd"] = bool(
                    self.window.decode_dmd_var.get())
            if getattr(
                    self._current_mfr.capabilities, "chain_deltas", False):
                deltas = list(getattr(self.window, "extract_delta_paths", []))
                if deltas:
                    extra_kwargs["deltas"] = deltas
            # Advanced dongle-decrypt (JJP): when the "Decrypt using the game's
            # HASP dongle" checkbox is on, route through the dongle-bearing
            # pipeline — it runs the game under an LD_PRELOAD shim so the game
            # decrypts its own assets via the plugged-in key (the escape hatch
            # for a title whose cipher isn't reverse-engineered yet).  It also
            # captures the game's crypto routines for the developer.  ISO mode
            # only (the early SSD branch above already returned).
            use_dongle = (
                getattr(self._current_mfr.capabilities, "dongle_extract", False)
                and getattr(self.window, "extract_dongle_var", None) is not None
                and self.window.extract_dongle_var.get())
            if use_dongle and hasattr(
                    self._current_mfr, "make_dongle_extract_pipeline"):
                self.pipeline = self._current_mfr.make_dongle_extract_pipeline(
                    in_path, output_path,
                    log_cb, phase_cb, progress_cb, chained_done_cb,
                    dev_capture=True)
            else:
                again["make"] = lambda src, done, m=self._current_mfr: m.make_extract_pipeline(
                    src, output_path, log_cb, phase_cb, progress_cb, done, **extra_kwargs)
                self.pipeline = self._current_mfr.make_extract_pipeline(
                    # PAD-2482: a whole project goes back over the original it was made from
                    restore["stock"] if restore.get("carried") and restore.get("stock") else in_path,
                    output_path,
                    log_cb, phase_cb, progress_cb, chained_done_cb,
                    **extra_kwargs,
                )
        # Live per-sound decode progress (Stern) updates keyed log lines in
        # place; harmless for plugins that never emit them.  Guard the call:
        # the JJP pipelines are ported standalone classes that don't inherit
        # BasePipeline, so they lack this hook — calling it unconditionally
        # raised AttributeError here on the main thread *before* the worker
        # thread started, leaving a phantom "running" UI (no worker, no log).
        self._wire_pipeline(self.pipeline)
        self._give_feed(self.pipeline, feed)
        if restore and hasattr(self.pipeline, "restore_project"):
            self.pipeline.restore_project = dict(restore, built=in_path)
        threading.Thread(target=self.pipeline.run, daemon=True).start()

    def _card_project_restore(self, in_path):
        """Simon (2026-12-04): "how on earth we can lose settings etc.. when the entire build was created by PAD
        itself" - when the card *in_path* carries the project it was built from, ask whether to restore it. Returns
        ``{}`` (extract the card as it is), ``None`` (cancelled) or ``{"stock": path}`` / ``{"original_out": path}``:
        the card to extract instead (the official image picked, or where the original is made again)."""
        from .core import project_carrier as PC
        if not PC.has_own(self._current_mfr):
            return self._carried_restore(in_path)
        try:
            from .plugins.stern import project_on_card as POC
            man = POC.card_manifest(in_path)
        except Exception:                                   # noqa: BLE001 - not a card that carries one
            man = None
        if not man:
            return {}
        made = " on %s" % man["made"] if man.get("made") else ""
        if man.get("kind") == "settings":
            # Simon (2026-12-05): "Standard - able to extract the card and reform" - the card's own files are the
            # project, its settings go back over them; nothing is made again
            choice = messagebox.askyesnocancel(
                "Restore the card's settings?",
                "PAD wrote this card with its settings (made with PAD %s%s): co-op, handicap, attract, the service "
                "menu, music modes, themes, modes and the rest.\n\n"
                "Yes: extract the card and put its settings back, so it can be changed and written again.\n\n"
                "No: extract the card without its settings.\n\n"
                "Cancel: don't extract." % (man.get("app", "?"), made), icon="question")
            if choice is None:
                return None
            return {"settings": True} if choice else {}
        choice = messagebox.askyesnocancel(
            "Restore the card's project?",
            "PAD wrote this card, and the card carries the project it was built from (made with PAD %s%s).\n\n"
            "Yes: restore the project. PAD makes the original card again, extracts it, and puts the project back: "
            "its settings, edits and picked files.\n\n"
            "No: extract the card as it is, without its project.\n\n"
            "Cancel: don't extract." % (man.get("app", "?"), made), icon="question")
        if choice is None:
            return None
        if not choice:
            return {}
        orig = man.get("original") or {}
        name = os.path.basename(str(orig.get("name") or "")) or "original card.raw"
        beside = os.path.join(os.path.dirname(in_path), name)
        if (os.path.isfile(beside) and orig.get("size") and os.path.getsize(beside) == orig.get("size")
                and os.path.normcase(os.path.abspath(beside)) != os.path.normcase(os.path.abspath(in_path))):
            return {"stock": beside}                        # the original is already here
        if man.get("undo"):
            stem, ext = os.path.splitext(name)
            out = beside
            if os.path.exists(out):
                out = os.path.join(os.path.dirname(in_path), "%s (original)%s" % (stem, ext or ".raw"))
            return {"original_out": out}
        # parity: a Spike 3 card is encrypted and keeps no undo data
        why = ("a Spike 3 card never keeps them" if POC.is_spike3(in_path)      # PAD-2146
               else "the card had no room for them")
        messagebox.showinfo(
            "Pick the original card",
            "This card's project was written without the original card's bytes (%s), "
            "so PAD needs the card it was built from: %s.\n\nPick that card image next. It is the official "
            "release, downloadable from Stern." % (why, name))
        picked = self.window.ask_open("extract_input", "Pick the original card image (%s)" % name)
        if not picked:
            return None
        picked = picked[0] if isinstance(picked, (list, tuple)) else picked
        if orig.get("size") and os.path.getsize(picked) != orig.get("size"):
            messagebox.showerror(
                "Not the original card",
                "%s is not the card this project was built from (its size is different).\n\nPick %s."
                % (os.path.basename(picked), name))
            return None
        return {"stock": picked}

    # -- PAD-2482: the project in another maker's card or update (core/project_carrier) --------
    def _carried_restore(self, in_path):
        """:meth:`_card_project_restore` for every maker but Stern: ``{}``, None (cancelled), or ``{"carried": True}``
        with ``"stock"``, the original to extract, for a whole project."""
        from .core import project_carrier as PC
        mfr = self._current_mfr
        man = PC.peek(mfr, in_path) if PC.offered(mfr) else None
        if not isinstance(man, dict):
            return {}                                   # none, or only the decrypt can tell: asked after it
        self._carried_asked = True
        choice = self._ask_carried(man, PC.where(mfr))
        if not choice:
            return None if choice is None else {}
        if man.get("kind") == "settings":
            return {"carried": True}
        stock = self._ask_carried_original(man, in_path, PC.where(mfr))
        return {"carried": True, "stock": stock} if stock else None

    @staticmethod
    def _ask_carried(man, to, after=False):
        """Whether to put the project *man* back. *after*: the Extract is already done, so there is no Cancel."""
        by = "made with PAD %s%s" % (man.get("app", "?"), " on %s" % man["made"] if man.get("made") else "")
        ask = messagebox.askyesno if after else messagebox.askyesnocancel
        cancel = "" if after else "\n\nCancel: don't extract."
        if man.get("kind") == "settings":
            return ask(
                "Restore the project's settings?",
                "PAD wrote this %s, and it carries the settings and custom modes of its project (%s).\n\n"
                "Yes: put them back, so the project can be changed and written again.\n\n"
                "No: only the game's files.%s" % (to, by, cancel), icon="question")
        return ask(
            "Restore the whole project?",
            "PAD wrote this %s, and it carries the project it was built from (%s).\n\n"
            "Yes: restore the project: its settings, edits, picked files and custom modes. PAD extracts the "
            "original it was built from, then puts the project back.\n\n"
            "No: extract this %s as it is, without its project.%s" % (to, by, to, cancel), icon="question")

    def _ask_carried_original(self, man, in_path, to):
        """The original a whole project was built from: the file of that name and size beside *in_path*, else the one
        picked. None when none was."""
        orig = man.get("original") or {}
        name = os.path.basename(str(orig.get("name") or "").replace("\\", "/"))
        size = orig.get("size")
        beside = os.path.join(os.path.dirname(in_path), name) if name else ""
        if (beside and size and os.path.isfile(beside) and os.path.getsize(beside) == size
                and os.path.normcase(os.path.abspath(beside)) != os.path.normcase(os.path.abspath(in_path))):
            return beside
        shown = name or "the original file"
        messagebox.showinfo(
            "Pick the original",
            "PAD needs the original this %s was built from: %s.\n\nPick that file next." % (to, shown))
        picked = self.window.ask_open("extract_input", "Pick the original (%s)" % shown)
        if not picked:
            return None
        picked = picked[0] if isinstance(picked, (list, tuple)) else picked
        if size and os.path.getsize(picked) != size:
            messagebox.showerror(
                "Not the original",
                "%s is not the file this project was built from (its size is different).\n\nPick %s."
                % (os.path.basename(picked), shown))
            return None
        return picked

    def _on_ui_wait(self, fn):
        """*fn()* on the UI thread, from a worker that waits for what it returns."""
        box, done = {}, threading.Event()

        def _q():
            try:
                box["got"] = fn()
            finally:
                done.set()
        self.msg_queue.put(UiCallMsg(_q))
        done.wait()
        return box.get("got")

    def _wrap_done_for_carried(self, done_cb, in_path, output_path, restore, again):
        """The project the card or update *in_path* carries, put back once its Extract is done. An encrypted update is
        asked about here: only the decrypt could tell that it carries one. *again*: ``make(src, done)``, this same
        Extract of another file."""
        from .core import project_carrier as PC
        mfr = self._current_mfr
        if PC.has_own(mfr) or not PC.offered(mfr):
            return done_cb
        asked, to = self._carried_asked, PC.where(mfr)
        stash = PC.stash_path(output_path)

        def log(text, level="info"):
            self.msg_queue.put(LogMsg(text, level))

        def bring(path, source):
            man = PC.bring_back(mfr, path, output_path, source, log=log)
            return "\nThe project's settings are restored." if man.get("kind") == "settings" \
                else "\nThe project is restored."

        def late():
            """``(success, what to add to the summary)`` for the project the decrypt found."""
            man = PC.peek(mfr, stash)
            if not isinstance(man, dict) or not self._on_ui_wait(lambda: self._ask_carried(man, to, after=True)):
                return True, ""
            if man.get("kind") == "settings":
                return True, bring(stash, in_path)
            stock = self._on_ui_wait(lambda: self._ask_carried_original(man, in_path, to))
            if not stock:
                log("The project was not restored: it needs the original it was built from.", "warning")
                return True, ""
            from .core.checksums import read_baseline_any
            with tempfile.TemporaryDirectory(prefix="pad_project_") as tmp:
                kept = os.path.join(tmp, PC.NAME)
                shutil.copyfile(stash, kept)
                first, got = set(read_baseline_any(output_path) or ()), []
                log("Extracting %s, the original the project was built from..." % os.path.basename(stock))
                pipe = again["make"](stock, lambda ok, text="", *a, **k: got.append((ok, text)))
                self.pipeline = pipe
                self._on_ui_wait(lambda: self._wire_pipeline(pipe))
                pipe.run()
                if not got or not got[0][0]:
                    return False, got[0][1] if got else "The original could not be extracted."
                root = os.path.abspath(output_path)
                for rel in first - set(read_baseline_any(output_path) or ()):
                    old = os.path.abspath(os.path.join(root, *rel.split("/")))
                    if old.startswith(root + os.sep) and os.path.isfile(old):
                        os.remove(old)                  # only the built one had it
                said = bring(kept, stock)
            self._last_extract_io = (stock, output_path)
            if mfr.capabilities.write:
                self._on_ui_wait(lambda: self.window.write_upd_var.set(stock))
            return True, said

        def wrapped(success, summary="", *args, **kwargs):
            try:
                if success and not self._cancel_requested:
                    if restore.get("carried"):
                        summary += bring(in_path, restore.get("stock") or in_path)
                    elif not asked and os.path.isfile(stash):
                        ok, said = late()
                        success, summary = ok, (summary + said if ok else said)
            except Exception as e:                      # noqa: BLE001 - the game's files are there either way
                log("The project could not be restored: %s" % e, "error")
                summary += "\nThe project it carries could not be restored: %s" % e
            finally:
                PC.drop_stash(output_path)
            done_cb(success, summary, *args, **kwargs)
        return wrapped

    def _carrier_for(self, original, assets_dir):
        """What a Write of another maker's puts in its card or update for PAD, or None."""
        from .core import project_carrier as PC
        mfr = self._current_mfr
        if PC.has_own(mfr) or not PC.offered(mfr):
            return None

        def log(text, level="info"):
            self.msg_queue.put(LogMsg(text, level))
        try:
            game = mfr.detect(original)
        except Exception:                               # noqa: BLE001
            game = None
        why = PC.cannot(mfr, getattr(game, "key", ""))
        if why:
            log("The project was not put in the %s for PAD: %s." % (PC.where(mfr), why))
            return None
        return PC.Carrier(assets_dir, mfr, source=original, log=log)

    @staticmethod
    def _extract_both_folder(parent, image_path, other_path):
        """The output folder one card of an Extract Both pair gets.

        Named after the CARD FILE, not "A"/"B": a folder called ``A`` tells
        you nothing three days later, and the card name already carries the
        title and the version, which is the whole reason the two are being
        compared.  Two cards with the same filename in different directories
        would land on one folder and the second run would extract over the
        first, so that case (only) falls back to the parent directory name.
        """
        stem = os.path.splitext(os.path.basename(image_path))[0]
        if stem == os.path.splitext(os.path.basename(other_path))[0]:
            here = os.path.basename(os.path.dirname(os.path.abspath(
                image_path))) or "card"
            stem = "%s (%s)" % (stem, here)
        return os.path.join(parent, stem)

    def _start_extract_both(self, path_a, path_b):
        """Extract card A, then card B, into one folder the user picks once.

        A tester wanted "a complete comparison in one action": the Compare
        report diffs digests and can never play a sound, so the follow-up is
        always two extracts.  This is those two extracts, back to back,
        through the ordinary Extract machinery — same tab, same phase row,
        same log, same Cancel — rather than a second, parallel runner.

        SEQUENTIAL, NOT SIDE BY SIDE.  One pipeline object, one run-state,
        one progress bar; two at once would fight over all three, and a Spike
        2 extract is disk-bound anyway, so the pair would not finish sooner.

        The chain is armed only once the first run has actually STARTED.
        ``_start_extract`` bails out at half a dozen guards (no output folder,
        an overwrite the user declines, nothing ticked), and an armed chain
        left behind by one of those would fire card B onto the end of some
        later, unrelated extract.
        """
        # Its OWN browse memory, and the fallbacks are both PARENT folders:
        # this picks the folder the two sub-folders go in, so offering the
        # last extract's output directly would nest the pair inside an
        # existing project.
        out_now = (self.window.extract_output_var.get() or "").strip()
        parent = filedialog.askdirectory(
            title="Extract both cards into this folder (one sub-folder each)",
            initialdir=(self.window.last_browse_dir("extract_both")
                        or self.window._initialdir_for(
                            os.path.dirname(out_now),
                            os.path.dirname(path_a))))
        if not parent:
            return
        self.window.remember_browse_dir("extract_both", parent)
        out_a = self._extract_both_folder(parent, path_a, path_b)
        out_b = self._extract_both_folder(parent, path_b, path_a)

        # A card image is a FILE, so the "From SSD" radio (if this plugin has
        # one and the user left it on a drive) has to come back to "From ISO"
        # or _start_extract would dispatch a physical-device read against a
        # path that is not a device.  The handler re-packs the picker rows to
        # match; setting the var alone would leave the drive picker on screen.
        src_var = getattr(self.window, "extract_input_source_var", None)
        if src_var is not None:
            src_var.set("iso")
            self.window._on_input_source_change("extract")
        self.window.extract_input_var.set(os.path.normpath(path_a))
        self.window.extract_output_var.set(os.path.normpath(out_a))
        self.window._notebook.select(self.window._tab_extract)
        self.window.append_log(
            "Extract Both: two cards, one after the other.\n"
            "  1. %s  ->  %s\n  2. %s  ->  %s"
            % (os.path.basename(path_a), out_a,
               os.path.basename(path_b), out_b), "info")

        before = self.pipeline
        self._chain_extract_next = (os.path.normpath(path_b),
                                    os.path.normpath(out_b))
        self._start_extract()
        if self.pipeline is before:
            # Never started — drop the queued second card on the floor rather
            # than let it ride on somebody else's run.
            self._chain_extract_next = None
            self.window.append_log(
                "Extract Both: the first extract didn't start, so the second "
                "card was not queued.", "info")

    def _run_chained_extract(self, in_path, out_path):
        """Second half of an Extract Both: point the Extract tab at card B and
        run it.  Nothing is re-armed here — the pair is two runs, not a queue,
        so a failure on B is just a failed extract."""
        self.window.extract_input_var.set(in_path)
        self.window.extract_output_var.set(out_path)
        self._start_extract()

    def _extract_will_produce_audio(self):
        """True when the Extract run being dispatched will actually emit
        audio files.  Plugins with per-type Extract checkboxes (Stern's
        Audio / Video / Images / Text) skip the audio phase entirely when
        Audio is unchecked — the chained Auto-name call-outs / music steps
        would then fail on an output with no WAVs (a tester: video-only
        extract still ran them and the log filled with errors).  The GUI
        greys those options out; this is the run-time gate that actually
        honours it.  Plugins without an Audio category always pass."""
        cats = (self._collect_extract_category_kwargs()
                .get("extract_categories"))
        if not cats or "audio" not in cats:
            return True
        return bool(cats["audio"])

    def _maybe_wrap_done_for_transcribe(self, original_done_cb, output_path):
        """If the user ticked the Auto-transcribe checkbox AND the
        active mfr supports it, return a wrapped done_cb that kicks
        off the transcribe pipeline after a successful Extract.
        Otherwise return the original done_cb unchanged.
        """
        if not getattr(
                self._current_mfr.capabilities, "transcribe", False):
            return original_done_cb
        if not getattr(self.window, "transcribe_var", None):
            return original_done_cb
        if not self.window.transcribe_var.get():
            return original_done_cb
        if not self._extract_will_produce_audio():
            return original_done_cb

        def wrapped(success, summary):
            if self._cancel_requested or not success:
                # Cancelled or failed → finalize now, don't chain.
                original_done_cb(success, summary)
                return
            # Defer the original done_cb until transcribe finishes,
            # otherwise the GUI's "Extract Complete" modal would steal
            # focus before transcribe even starts.
            self.msg_queue.put(LogMsg(
                "Extract done; chaining auto-transcribe...", "info"))
            # wrapped() runs on the Extract pipeline's worker thread.
            # Hop to the UI loop before touching the window
            # inside _start_transcribe (set_running, reset_steps, etc.)
            # -- root.after(0, ...) is the cheapest cross-thread hand-off.
            self.root.after(0, lambda: self._start_transcribe(
                assets_dir_override=output_path,
                outer_done_summary=summary,
                outer_done_cb=original_done_cb,
            ))
        return wrapped

    #: the tabs an elevated start with ``--direct-ssd <tab>`` reopens on (PAD-1563; nothing starts one since
    #: PAD-2232, but an old shortcut still lands on the tab)
    DIRECT_SSD_TABS = ("extract", "write")

    def _resume_direct_ssd(self, tab):
        """A run started with ``--direct-ssd <tab>``: back on *tab*
        with From SSD picked, so the drive and output folder the settings
        kept are all there is to check."""
        if tab not in self.DIRECT_SSD_TABS:
            return
        mfr = self._current_mfr
        if mfr is None or not getattr(mfr.capabilities, "direct_ssd", False):
            return
        try:
            self.window.select_tab(tab)
            var = getattr(self.window, "%s_input_source_var" % tab, None)
            if var is not None:
                var.set("ssd")
        except Exception:                               # noqa: BLE001
            log.warning("could not reopen %s on From SSD", tab,
                        exc_info=True)

    # ------------------------------------------------------------------
    # Direct-SSD extract (JJP-only as of v0.6.5)
    # ------------------------------------------------------------------

    def _start_direct_ssd_extract(self):
        """Dispatch the Direct-SSD extract pipeline from the GUI."""
        device_path = self.window.extract_drive_var.get().strip()
        output_path = self.window.extract_output_var.get().strip()
        override_raw = (self.window
                        .extract_partition_override_var.get().strip())

        if not device_path:
            noun = self._current_mfr.direct_medium_noun
            messagebox.showwarning(
                f"No {noun} selected",
                f"Pick the {noun} from the list.\n\n"
                f"If the list is empty, make sure the {noun} is connected, "
                f"then press Refresh.")
            return
        if not output_path:
            messagebox.showwarning(
                "Missing Output",
                "Please select an output folder.")
            return
        # What the card in the reader really is, before any of the work
        # (PAD-122) — the file branch asks the same question of its image.
        if not self._source_note_accepted(device_path):
            return
        if self._extract_overwrite_risk(output_path):
            if not messagebox.askyesno(
                "Output Folder Not Empty",
                "The output folder already contains files this extract "
                "would overwrite.\n\nContinue?",
                icon="warning",
            ):
                return

        partition_override = None
        if override_raw:
            try:
                partition_override = int(override_raw)
            except ValueError:
                messagebox.showerror(
                    "Invalid partition number",
                    f"\"Force partition #\" must be a whole number "
                    f"(got: {override_raw!r}).\n\n"
                    f"Leave blank to auto-discover.")
                return

        self._record_path_history(extract_output=output_path)
        self._save_settings()

        # Point the shared assets folder at this extract's output dir so the
        # Replace / Write / Mod Pack tabs default to what we just pulled off the
        # card (same as the file Extract path).
        self.window.write_assets_var.set(output_path)

        if not App._keep_first(self, output_path):
            return
        self._active_mode = "extract"
        self._current_run_is_direct_ssd = True
        self._cancel_requested = False
        self.window.set_running(True, mode="extract")
        # Restore the standard Extract phase tuple (a prior chained
        # transcribe / Music-ID run may have swapped it) before resetting.
        self.window._refresh_extract_phases()
        self.window.reset_steps(mode="extract")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        # Chain auto-name (transcribe + music-ID) after a successful Direct-SD
        # extract, exactly like the file Extract path: wrap done_cb inner-first
        # (music-ID runs AFTER transcribe).  Each wrap is a no-op when its
        # checkbox is off.
        chained_done_cb = self._maybe_wrap_done_for_music_id(
            done_cb, output_path)
        chained_done_cb = self._maybe_wrap_done_for_transcribe(
            chained_done_cb, output_path)
        feed, chained_done_cb = self._extract_feed(
            output_path, chained_done_cb)
        # PAD-2232: on Windows without Administrator the card work runs in the elevated helper and the window
        # stays as it is (core/elevated_pipeline.py); Windows asks once, as the read starts
        from .core.elevated_pipeline import make_pipeline
        self.pipeline = make_pipeline(
            self._current_mfr, "make_direct_ssd_extract_pipeline",
            (device_path, output_path), dict(
                partition_override=partition_override,
                **({"decode_dmd": bool(self.window.decode_dmd_var.get())}
                   if self._current_mfr.direct_ssd_decode_dmd else {}),
                **self._collect_asset_filter_kwargs(),
                **self._collect_extract_category_kwargs(),
                **self._collect_duration_names_kwargs()),
            log_cb, phase_cb, progress_cb, chained_done_cb)
        # Guard: non-BasePipeline plugins (e.g. JJP) lack this hook — see the
        # matching call in the basic-extract path above.
        self._wire_pipeline(self.pipeline)
        self._give_feed(self.pipeline, feed)
        threading.Thread(target=self.pipeline.run, daemon=True).start()

    def _collect_asset_filter_kwargs(self):
        """Build the per-category extract-filter kwargs for the
        manufacturer's pipeline factory.

        Only the plugins that advertise ``capabilities.asset_filters``
        get these kwargs (returning an empty dict otherwise keeps
        every other plugin's factory signature unchanged).  JJP maps
        them directly onto the upstream pipeline's
        ``extract_graphics`` / ``extract_sounds`` / ``full_dump``
        constructor params.
        """
        if (self._current_mfr is None
                or not getattr(
                    self._current_mfr.capabilities, "asset_filters",
                    False)):
            return {}
        return {
            "extract_graphics": bool(
                self.window.extract_graphics_var.get()),
            "extract_sounds": bool(
                self.window.extract_sounds_var.get()),
            "full_dump": bool(
                self.window.extract_filesystem_var.get()),
        }

    def _source_note_accepted(self, path):
        """Show the plugin's ``source_note`` for *path*; False = user backed
        out (PAD-122).

        The note is about the SOURCE IMAGE, so both jobs that read one — the
        Extract and the Build — ask before they start rather than after: a
        Stern multi-boot card holds several games and both jobs cover exactly
        the first one, which is an hour of replacing assets before the result
        says so.  A plugin that has nothing to say returns "" and no dialog is
        shown; a probe that throws is not allowed to block the run.
        """
        try:
            note = self._current_mfr.source_note(path)
        except Exception:
            return True
        if not note:
            return True
        return bool(messagebox.askyesno(
            getattr(self._current_mfr, "source_note_title",
                    "About this image"),
            note + "\n\nContinue?", icon="warning"))

    def _extract_overwrite_risk(self, output_path):
        """True if this extract would actually overwrite something in
        *output_path* (drives the "Output Folder Not Empty" confirm).

        For plugins with per-type Extract checkboxes the category keys map
        1:1 onto the output subfolders (audio/ video/ images/ text/), so
        only the SELECTED categories' non-empty subfolders count —
        a tester deleted audio/ to re-extract audio alone and still got
        warned about the leftover video/ + images/.  Top-level sidecars
        (.checksums.md5, callouts.csv, ...) are app-regenerated metadata,
        not user edits, so they don't count.  Plugins without categories
        keep the conservative any-content check."""
        if not os.path.isdir(output_path):
            return False
        cats = (self._collect_extract_category_kwargs()
                .get("extract_categories"))
        if getattr(self._current_mfr.capabilities if self._current_mfr
                   else None, "extract_categories_extra", False):
            cats = None
        try:
            if not cats:
                return bool(os.listdir(output_path))
            return any(
                selected and os.path.isdir(os.path.join(output_path, key))
                and os.listdir(os.path.join(output_path, key))
                for key, selected in cats.items())
        except OSError:
            return False

    def _collect_extract_category_kwargs(self):
        """Build the ``extract_categories={key: bool}`` kwarg for the extract
        factory from the per-type checkboxes (capabilities.extract_categories).

        Empty dict for plugins without the capability (keeps their factory
        signature unchanged).  Used by Stern (Audio / Video / Images / Text)."""
        if (self._current_mfr is None
                or not getattr(self._current_mfr.capabilities,
                               "extract_categories", ())):
            return {}
        vars_ = getattr(self.window, "_extract_category_vars", {}) or {}
        if not vars_:
            return {}
        return {"extract_categories":
                {key: bool(var.get()) for key, var in vars_.items()}}

    def _collect_duration_names_kwargs(self):
        """``{"duration_names": bool}`` for plugins that advertise
        ``capabilities.audio_duration_names`` (length-prefixed extract audio
        filenames); empty dict otherwise so other factories' signatures stay
        unchanged."""
        if (self._current_mfr is None
                or not getattr(self._current_mfr.capabilities,
                               "audio_duration_names", False)):
            return {}
        return {"duration_names":
                bool(self.window.duration_names_var.get())}

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def _strangers_ok(self, image_path):
        """PAD-1531: an image that lets other computers than this one in over the network (someone else's image,
        built with remote access on) is written only when the user says so: written onto the machine, it would let
        that person in."""
        from .core import card_extras, ssh_card
        try:
            state = ssh_card.inspect_image(image_path)
            if not state.get('enabled'):
                return True
            rec = card_extras.load(self.window.write_assets_var.get().strip())
            strangers = card_extras.others(state.get('public_keys', ''), (rec or {}).get('public_keys') or '')
        except Exception:                               # noqa: BLE001 - nothing to say about an unreadable image
            return True
        if not strangers:
            return True
        many = len(strangers) > 1
        return messagebox.askyesno(
            'Remote access',
            "This image lets %s in over the network: %s.\n\nA machine running a card written from it would let "
            "%s in, with full control of the machine.\n\nWrite it anyway? To take %s off first, use \"Use a card "
            "image file...\" under Remote access on the Network tab." % (
                '%d other computers' % len(strangers) if many else 'another computer',
                ', '.join(card_extras.key_name(k) for k in strangers),
                'them' if many else 'it', 'them' if many else 'it'),
            icon='warning')

    def _extras_form_problem(self):
        service = getattr(self.window, 'service', None)
        extras = service('network') if callable(service) else None
        return extras.get('error', '') if extras is not None else ''

    def _refuses_other_game(self, original, assets_dir):
        """PAD-2515: the build's first check refuses this card as another
        game's, so there is nothing to ask about it."""
        try:
            return bool(self._current_mfr.refuses_other_game(
                original, assets_dir))
        except Exception:                               # noqa: BLE001
            return False

    def _start_write(self, chain_flash_device=None, again=False,
                     chain_flash_verify=True, chain_flash_keep_data=False,
                     chain_flash_full_check=False,
                     chain_send=None):
        """Dispatch a Build.  ``chain_flash_device`` (the Build / flash
        dialog with both sections ticked) makes a successful build chain
        straight into flashing its output onto that device — armed only at
        dispatch, after every validation prompt, so an aborted build never
        leaves a flash queued.

        *again*: the same build, started over at the bigger SD card size the
        user just said Yes to (:meth:`_offer_bigger_card`).  The questions
        they answered for it a moment ago (what the original is, the project
        folder, replacing the file at the output) are not asked twice; a
        different file at the output, from the new size's default name, still
        is."""
        if not again:
            self._card_sizes_tried = []
        if self._extras_form_problem():
            messagebox.showerror('Remote access', self._extras_form_problem())
            return
        if not self._current_mfr.capabilities.write:
            return

        # Restore the standard write phase row in case a prior flash-image run
        # left it showing the Check/Write/Flush steps (set_write_phases swaps
        # it; this picks the correct build/direct tuple back).
        self.window._refresh_extract_phases()

        # Direct-SSD write branch (see _start_extract for the
        # symmetric extract version).  In SSD mode there is no
        # original ISO and no output folder — the SSD itself is the
        # destination.
        if (self._current_mfr.capabilities.direct_ssd
                and getattr(self._current_mfr, "direct_ssd_write", True)
                and getattr(self.window, "write_input_source_var", None)
                is not None
                and self.window.write_input_source_var.get() == "ssd"):
            self._start_direct_ssd_write()
            return

        original = self.window.write_upd_var.get().strip()
        assets_dir = self.window.write_assets_var.get().strip()
        output_dir = self.window.write_output_var.get().strip()

        if not original:
            messagebox.showwarning("Missing Input",
                "Please select the original file.")
            return
        if not os.path.isfile(original):
            messagebox.showerror("File Not Found",
                f"Original file not found:\n{original}")
            return
        if not assets_dir:
            messagebox.showwarning("Missing Input",
                "Please select the modified assets folder.")
            return
        if not os.path.isdir(assets_dir):
            messagebox.showerror("Invalid Folder",
                f"Folder not found:\n{assets_dir}")
            return
        if self._extract_in_the_way(assets_dir):
            return
        from .core.ssh_card import validate_request
        from .core.card_extras import ExtrasError
        try:
            validate_request(original, assets_dir)
        except ExtrasError as e:
            messagebox.showerror('Remote access', str(e))
            return
        if not output_dir:
            messagebox.showwarning("Missing Input",
                "Please select an output folder.")
            return

        # Resolve the output filename.  The Write tab's File Name box carries
        # the built file's name — pre-filled with the original's name plus the
        # plugin's distinguishing suffix (e.g. Stern's "-modified"), editable by
        # the user.  Fall back to that same default here if the box is somehow
        # empty (older settings, scripted call).  A full file path typed into
        # the Output Folder box is still honoured directly.
        build_name = ""
        name_var = getattr(self.window, "write_filename_var", None)
        if name_var is not None:
            build_name = name_var.get().strip()
        if os.sep in build_name or (os.altsep and os.altsep in build_name):
            messagebox.showwarning("Invalid File Name",
                "The build's File Name can't contain a folder separator.\n\n"
                "Set the destination folder in Build Location and keep File "
                "Name to a plain file name.")
            return
        if not build_name:
            build_name = os.path.basename(original)
            suffix = getattr(self._current_mfr, "write_output_suffix", "")
            if not suffix and getattr(
                    self._current_mfr.capabilities, "flash_image", False):
                suffix = self._current_mfr.flash_name_suffix
            if suffix:
                stem, ext = os.path.splitext(build_name)
                build_name = f"{stem}{suffix}{ext}"
        # Force the plugin's required output extension (e.g. Stern Spike 2's
        # ".raw", CGC's ".img") so a user-typed name is never extensionless or
        # in the wrong format for the machine's imaging tools.
        build_name = self._current_mfr.force_write_ext(build_name)
        primary_ext = (self._current_mfr.input_spec.extensions[0].lower()
                       if self._current_mfr.input_spec.extensions else "")
        if primary_ext and output_dir.lower().endswith(primary_ext):
            output_path = output_dir
        else:
            output_path = os.path.join(output_dir, build_name)

        if os.path.abspath(output_path) == os.path.abspath(original):
            messagebox.showerror("Same File",
                "The build's name matches the original file.\n\n"
                "Rename the build (File Name) or choose a different output "
                "folder so it doesn't overwrite the original.")
            return

        # The Write tab's SD card size (Stern Spike 2, card_size.py): a size
        # this original can't be built at (a multi-boot or hand-edited card),
        # or this computer can't grow a card to, is refused NOW, in the words
        # the tab shows under the control - not by the overwrite prompt below
        # as its "can't be updated" reason, and not by the engine after every
        # replacement has been staged.  The Build / flash dialog asks the
        # same before its own questions (WriteTab._build_refusal); this is
        # the check for every other way a build starts.
        problem = self.window.card_size_problem()
        if problem:
            from .webui.tabs.write import CARD_SIZE_WAY_BACK
            messagebox.showerror("SD card size",
                                 f"{problem}\n\n{CARD_SIZE_WAY_BACK}")
            return

        # Make the destination folder NOW, before any of the work.  A Build
        # Location that isn't on disk yet used to fail deep inside the write
        # with "[Errno 2] No such file or directory: <the build file>", a
        # minute-plus in and naming the file instead of the missing folder
        # (see core.build_output).
        dest_err = build_output.ensure_dir_for(output_path)
        if dest_err:
            messagebox.showerror("Build Location", dest_err)
            return

        # What the original really is (PAD-122): a multi-boot card builds as a
        # multi-boot card with its FIRST image changed, and the user has to
        # know that before the edits go in, not after.
        if not again and not self._source_note_accepted(original):
            return

        # Collision check: warn before clobbering an existing build with the
        # same name (a re-build, or a name the user picked that's already
        # taken).  Overwriting the original is caught above; everything else is
        # the user's call.  A build this app made from this same original and
        # project, untouched since, can be UPDATED in place instead — only
        # what changed since it was built is written, which on a mod with
        # hundreds of replaced videos is minutes rather than a rebuild — so
        # the prompt offers that first when the plugin keeps a build record
        # (core.registry.Manufacturer.build_update_reason).  This is the ONE
        # overwrite prompt: the Build button's own click handler used to ask
        # the same question a second time.
        update = None
        update_from = ""
        if os.path.exists(output_path):
            if again and os.path.abspath(output_path) == os.path.abspath(
                    getattr(self, "_last_build_output", None) or ""):
                # the file the user already agreed to replace, left as it
                # was by the refusal; a new SD card size is a whole build
                update = False
            else:
                update = self._confirm_build_over(original, assets_dir,
                                                  output_path)
                if update is None:
                    return
        elif not again:
            # PAD-2008: a new File Name, while this project's last build
            # (under its old name) could still be updated: offer to copy it
            # to the new name and update the copy, keeping the old file.
            update_from = self._offer_update_as_new(original, assets_dir,
                                                    output_path)
            if update_from is None:
                return

        # Catch the silent "assigned replacements for one folder, then pointed
        # Build at another" trap: the Write flow's folder-match guard would
        # drop those assignments and quietly build an unmodified image.  Warn
        # before we do all the work.
        mismatches = self.window.replacement_folder_mismatches(assets_dir)
        if mismatches and not again:
            recorded = recorded_replacement_counts(
                assets_dir, [kind for kind, _n, _f in mismatches])
            if not messagebox.askyesno(
                MISMATCH_TITLE,
                replacement_mismatch_message(assets_dir, mismatches, recorded,
                                             action="build")):
                return

        # A build carries the folder's replacements, not the folder's
        # contents, so building an extract of a modded card onto a different
        # card silently drops every mod that was baked into the first one.
        from .core.extract_source import other_card_recorded
        other = other_card_recorded(assets_dir, original)
        if (other and not again
                and not self._refuses_other_game(original, assets_dir)
                and not messagebox.askyesno(
                    OTHER_CARD_TITLE,
                    other_card_message(assets_dir, other, original))):
            return

        # Simon (2026-12-21): a replacement whose file can't be found stays in the
        # project; the Write names them and asks before it builds without them.
        if not again:
            from .core import staged_changes as _sc
            gone = _sc.missing_files(assets_dir)
            if gone and not messagebox.askyesno(
                    "Replacement files not found",
                    _sc.missing_files_message(gone), icon="warning"):
                return

        # Validate a manual update-version date (BOF, Auto unchecked).
        if getattr(self._current_mfr.capabilities,
                   "write_version_date", False):
            err = self.window.write_version_validation_error()
            if err:
                messagebox.showwarning("Invalid Version Date", err)
                return

        self._record_path_history(write_original=original,
                                  write_assets=assets_dir,
                                  write_output=output_dir)
        self._save_settings()

        if not App._keep_first(self, assets_dir):
            return
        self._active_mode = "write"
        self._scene_edits_run = assets_dir      # PAD-251: its scene edits, once it succeeds
        self._built_point = self._kept_point
        self._cancel_requested = False
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        if other:
            # In the log as well as the dialog: this is the line that answers
            # "why is my card stock again?" in a log posted days later.
            log_cb("This project folder was extracted from \"%s\", not from "
                   "the card being built (\"%s\"). Only this folder's "
                   "replacements are applied, so any mod baked into \"%s\" "
                   "by an earlier build is not on this card."
                   % (other, os.path.basename(original), other), "warning")

        write_kwargs = {}
        if getattr(self._current_mfr.capabilities,
                   "write_version_date", False):
            # None in Auto mode; an explicit "YYYY.MM.DD" when the user
            # unchecks Auto and types one.  validate_write() already
            # blocked an invalid manual entry before we got here.
            write_kwargs["version_date_override"] = (
                self.window.write_version_override())

        if getattr(self._current_mfr.capabilities,
                   "audio_loop_inject", False):
            write_kwargs["loop_names"] = self.window.audio_loop_basenames(
                assets_dir)

        if getattr(self._current_mfr.capabilities,
                   "audio_keep_length_override", False):
            write_kwargs["keep_full_length_names"] = (
                self.window.audio_keep_full_rels(assets_dir))

        # Machine-render previews (Advanced audio options) land next to this
        # build's output; must be set before the pipeline spawns workers.
        self._apply_audio_preview_env(output_path)
        # The Write tab's grow-the-game-program option, re-mirrored right
        # before the pipeline reads it (belt and braces: it is also set at
        # startup and on every toggle).
        self._apply_text_grow_env(self.window.text_grow_enabled())
        # The Write tab's SD card size, the same way, and its "as small as
        # it can be".
        self._apply_card_size_env(self.window.card_size_choice())
        self._apply_card_fit_env(self.window.card_fit_enabled())
        self._apply_card_fit_spare_env(self.window.card_fit_spare_choice())
        if self._current_mfr.supports_build_update():
            write_kwargs["update"] = update
            if update_from:
                write_kwargs["update_from"] = update_from
        self._chain_flash_after_build = (
            (chain_flash_device, output_path, bool(chain_flash_verify))
            + ((bool(chain_flash_keep_data), True) if chain_flash_full_check
               else (True,) if chain_flash_keep_data else ())
            if chain_flash_device else None)
        # PAD-1397: Send to machine - armed at dispatch, like the flash
        self._chain_send_after_build = ((chain_send, output_path)
                                        if chain_send else None)
        # what _offer_bigger_card needs if this build is refused for room
        self._last_build_output = output_path
        self._custom_game_build = (assets_dir, output_path)     # PAD-2287, for _job_done
        self._space_refusal = None
        carry = self._carrier_for(original, assets_dir)         # PAD-2482
        if carry is not None:
            def done_cb(*a, _done=done_cb, **k):
                carry.close()
                _done(*a, **k)
        done_cb = App._noting_project(self, done_cb, assets_dir, output_path)
        self.pipeline = self._current_mfr.make_write_pipeline(
            original, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb,
            **write_kwargs,
        )
        if carry is not None:
            self.pipeline.carry = carry
        # PAD-2140: another maker's default settings ride inside its build
        self._hand_default_settings(self.pipeline, assets_dir)
        # DragonRR (2026-12-07, PLAN-progress-bar.md): the line under the bar
        self._wire_pipeline(self.pipeline)
        threading.Thread(
            target=self._run_pipeline_with_audio, args=(assets_dir,),
            kwargs={"original": original}, daemon=True).start()

    def _offer_update_as_new(self, original, assets_dir, output_path):
        """PAD-2008: the prompt for a Build to a file that doesn't exist yet,
        when this project already has a build under another name that could
        be updated in place (in the project's build folder or the Build
        Location).

        Returns that build's path to copy it to *output_path* and update the
        copy, ``""`` to build from the original (also when there is nothing
        to offer), ``None`` when the user cancelled.  The old build is never
        changed either way."""
        mfr = self._current_mfr
        if not mfr.supports_build_update():
            return ""
        # The newest build that can be updated, not just the newest build: a
        # later one made with modes, by an older app or for another card size
        # must not hide an earlier one that still can be.  When none can, the
        # newest one's reason is said, so a new name never builds from the
        # original without a word (a renamed build got no question at all).
        last, why, newest = "", "", ""
        try:
            from .core.extract_source import project_builds
            for card in project_builds(assets_dir,
                                       also=os.path.dirname(output_path),
                                       skip=output_path):
                try:
                    reason = mfr.build_update_reason(original, assets_dir,
                                                     card)
                except Exception as e:  # noqa: BLE001 - say it, don't hide it
                    reason = str(e) or type(e).__name__
                if reason is None:
                    last = card
                    break
                if not newest:
                    newest, why = card, reason
        except Exception:
            return ""
        new = os.path.basename(output_path)
        if not last:
            if not newest:
                return ""
            old = os.path.basename(newest)
            if not messagebox.askokcancel(
                    "Build the new file from the original?",
                    f"Your last build of this project, {old}, can't be "
                    f"updated into the new file, because "
                    f"{str(why).rstrip('.')}.\n\n"
                    f"{new} will be built from the original, which takes "
                    f"longer. {old} is kept as it is.",
                    icon="question"):
                return None
            return ""
        old = os.path.basename(last)
        choice = messagebox.askyesnocancel(
            "Save the update as a new file?",
            "Your last build of this project can be updated into the new "
            f"file instead of building it from the original:\n\n{old}\n\n"
            f"in {os.path.dirname(last)}\n\n"
            f"Yes: copy it to {new} and update the copy. Only what changed "
            f"since that build is written, and {old} is kept as it is.\n\n"
            f"No: build {new} from the original.\n\nCancel: don't build.",
            icon="question")
        if choice is None:
            return None
        return last if choice else ""

    def _confirm_build_over(self, original, assets_dir, output_path):
        """The prompt for a Build whose output file already exists.

        Returns ``True`` to update that build in place, ``False`` to build
        whole and overwrite it, ``None`` when the user cancelled.  The update
        is offered only when the plugin keeps a build record and that record
        vouches for the file (``build_update_reason`` answers None); otherwise
        the plain overwrite question is asked, and for a plugin that could
        have updated, the reason it can't is part of it — "the file has
        changed since it was built" is the difference between a rebuild the
        user expected and one they didn't."""
        name = os.path.basename(output_path)
        folder = os.path.dirname(output_path)
        why = None
        if self._current_mfr.supports_build_update():
            why = self._current_mfr.build_update_reason(
                original, assets_dir, output_path)
            if why is None:
                choice = messagebox.askyesnocancel(
                    "Update the last build?",
                    f"{name}\n\nin {folder}\n\nis a build this app made from "
                    "this original and project, and it is still exactly as "
                    "that build left it.\n\n"
                    "Yes: update it in place. Only what changed since it was "
                    "built is written, and the card image is not copied "
                    "again.\n\n"
                    "No: build it again from the original and overwrite it."
                    "\n\nCancel: don't build.",
                    icon="question")
                return None if choice is None else bool(choice)
        detail = ""
        if why:
            detail = (f"\n\nIt can't be updated in place ({why}), so the "
                      "build starts from the original.")
        if not messagebox.askyesno(
                "File Exists",
                f"A file named:\n\n    {name}\n\nalready exists in:\n{folder}"
                f"\n\nBuilding will overwrite it.{detail}\n\nContinue?",
                icon="warning"):
            return None
        return False

    # ------------------------------------------------------------------
    # Direct-SSD write (JJP-only as of v0.6.5)
    # ------------------------------------------------------------------

    def _start_direct_ssd_write(self):
        """Dispatch the Direct-SSD write pipeline from the GUI."""
        if self._extras_form_problem():
            messagebox.showerror('Remote access', self._extras_form_problem())
            return
        from .core.card_extras import configuration, ExtrasError
        try:
            if configuration(self.window.write_assets_var.get().strip()) is not None:
                raise ExtrasError('Build the complete image to turn remote access (SSH) on or off, then flash it. Direct-SD/SSD cannot change the system partition.')
        except ExtrasError as e:
            messagebox.showerror('Remote access', str(e))
            return
        device_path = self.window.write_drive_var.get().strip()
        assets_dir = self.window.write_assets_var.get().strip()
        override_raw = (self.window
                        .write_partition_override_var.get().strip())

        if not device_path:
            noun = self._current_mfr.direct_medium_noun
            messagebox.showwarning(
                f"No {noun} selected",
                f"Pick the {noun} from the list.\n\n"
                f"If the list is empty, make sure the {noun} is connected, "
                f"then press Refresh.")
            return
        if not assets_dir:
            messagebox.showwarning(
                "Missing Input",
                "Please select the modified assets folder.")
            return
        if not os.path.isdir(assets_dir):
            messagebox.showerror(
                "Invalid Folder",
                f"Folder not found:\n{assets_dir}")
            return
        if self._extract_in_the_way(assets_dir):
            return

        partition_override = None
        if override_raw:
            try:
                partition_override = int(override_raw)
            except ValueError:
                messagebox.showerror(
                    "Invalid partition number",
                    f"\"Force partition #\" must be a whole number "
                    f"(got: {override_raw!r}).\n\n"
                    f"Leave blank to auto-discover.")
                return

        # What the card in the reader really is (PAD-122): a multi-boot card
        # takes the edits into its FIRST image and keeps the rest.
        if not self._source_note_accepted(device_path):
            return

        # Last-chance confirmation — Direct-SSD writes go straight to
        # the connected drive with no undo.  The red warning above
        # the panel says this too; one more nag here costs the user
        # nothing and prevents a misclick on the wrong drive.
        noun = self._current_mfr.direct_medium_noun
        if not messagebox.askyesno(
            f"Write to the {noun}?",
            f"This changes the game files on the {noun} itself:"
            f"\n\n  {device_path}\n\n"
            f"No image file is made.\n\n"
            f"Proceed?",
        ):
            return

        self._record_path_history(write_assets=assets_dir)
        self._save_settings()

        if not App._keep_first(self, assets_dir):
            return
        self._active_mode = "write"
        self._scene_edits_run = assets_dir      # PAD-251: its scene edits, once it succeeds
        self._built_point = self._kept_point
        self._current_run_is_direct_ssd = True
        self._cancel_requested = False
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        ssd_write_kwargs = {}
        if getattr(self._current_mfr.capabilities,
                   "audio_keep_length_override", False):
            ssd_write_kwargs["keep_full_length_names"] = (
                self.window.audio_keep_full_rels(assets_dir))
        # PAD-2232: the card work in the elevated helper when this window has no Administrator
        from .core.elevated_pipeline import make_pipeline
        self.pipeline = make_pipeline(
            self._current_mfr, "make_direct_ssd_write_pipeline",
            (device_path, assets_dir),
            dict(partition_override=partition_override, **ssd_write_kwargs),
            log_cb, phase_cb, progress_cb, done_cb)
        # PAD-2504: the Default Settings tab's values, where this write takes them
        self._defaults_baked = False
        if self._current_mfr.direct_ssd_default_settings:
            self._hand_default_settings(self.pipeline, assets_dir)
        # DragonRR (2026-12-07, PLAN-progress-bar.md): the line under the bar
        self._wire_pipeline(self.pipeline)
        threading.Thread(
            target=self._run_pipeline_with_audio, args=(assets_dir,),
            daemon=True).start()

    def _on_build_flash_request(self, build_path, device_path, verify=True,
                                keep_data=False, full_check=False):
        """The Build / flash dialog's build section was ticked: build to
        *build_path*, then (when *device_path* is set) chain a flash of the
        fresh build onto that card - read back afterwards unless *verify* is
        False (the dialog's "Skip verify", PAD-217), keeping the card's own
        settings, audits and high scores with *keep_data* (PAD-736).

        The dialog's Build-to box may have been edited — push it back into
        the Write tab's Output Folder + File Name so ``_start_write`` (and
        the tab itself) agree on the destination."""
        folder, name = os.path.split((build_path or "").strip())
        if folder:
            self.window.write_output_var.set(folder)
        if name and getattr(self.window, "write_filename_var", None):
            self.window.write_filename_var.set(name)
        keep = {"chain_flash_keep_data": True} if keep_data else {}
        if full_check:
            keep["chain_flash_full_check"] = True
        self._start_write(chain_flash_device=device_path,
                          chain_flash_verify=verify, **keep)

    def _start_flash_image(self, image_path, device_path, menu_only=False,
                           target=None, disk_mode=None, image=None,
                           from_iso=None, verify=True, keep_data=False, keep_network=False,
                           full_check=False):
        """Flash a pre-built image onto a card (dd-style whole-image write).

        ``keep_network`` (PAD-1467) puts the project's network options (remote access, Wi-Fi, remote buttons) on
        a copy of the image first and writes that (:mod:`core.network_keep`), where a flash without it refuses an
        image that lacks them.  With ``menu_only`` they go on the card after the menu instead (PAD-2852).

        ``menu_only`` writes ONLY the boot menu partition onto a card this
        image was already flashed from - 350 MB rather than the whole image,
        and the machine's own settings and scores survive it.  The core
        refuses outright if the card is not that card
        (:func:`core.rawdevice.flash_menu_to_device`).

        ``keep_data`` writes the whole image but keeps the card's own
        settings, audits and high scores (PAD-736,
        :func:`core.rawdevice.card_data_overlay`).

        The image + target card were collected and confirmed by the flash
        dialog (``webui/write_dialogs.py``); this just runs the
        manufacturer's flash pipeline through the normal status area.  Admin and
        the destructive-write confirmation are enforced in the dialog before we
        get here."""
        mfr = self._current_mfr
        if mfr is None or not mfr.capabilities.flash_image:
            return
        if self._extras_form_problem():
            messagebox.showerror('Remote access', self._extras_form_problem())
            return
        from .core.ssh_card import guard_flash
        from .core.card_extras import ExtrasError
        keep_network = bool(keep_network and getattr(mfr, "flash_keep_network", False))
        if not keep_network:
            try:
                guard_flash(self.window.write_assets_var.get().strip(), image_path)
            except ExtrasError as e:
                messagebox.showerror('Remote access', str(e))
                return
        if not menu_only and not self._strangers_ok(image_path):
            return
        # ``target`` (item 123): the dialog's second place for the image - the
        # game's own disk in a dock, installed here.  On Windows that hands the
        # disk to WSL whole, which is the elevation gate Direct-SSD stands behind.
        to_disk = bool(target) and target != "stick"
        if to_disk:
            if not getattr(mfr, "install_to_disk_phases", ()):
                return

        self._save_settings()
        self._active_mode = "write"
        # A flash is a raw-device write — mark it so a success auto-dismisses
        # the macOS Full Disk Access banner (proof FDA works), same as Direct-SD.
        self._current_run_is_direct_ssd = True
        self._flash_run_active = True
        self._cancel_requested = False
        # Show the flash-specific phase row (Check card / Write image / Flush)
        # - and PUT IT IN THE FOOTER, whatever tab the flash was started from.
        # Multi-boot's Build / flash card can start one, and its own four
        # chips said nothing about a raw-device write (David: "the progress
        # bar status checkpoint need to be changed to the 'write' ones while
        # i'm writing an image"); set_running(False) hands the footer back.
        self.window.set_write_phases(
            getattr(mfr, "install_to_disk_phases", ()) if to_disk
            else getattr(mfr, "menu_flash_phases", ()) if menu_only
            else getattr(mfr, "flash_phases", ()))
        self.window.show_phase_row("write", borrow=True)
        self.window.set_running(True, mode="write")
        # The Flash button doubles as this run's live Cancel (set_running
        # restores it when the run ends, whatever way it ends).
        self.window.set_flash_running(True)
        self.window.reset_steps(mode="write")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        # A flash that FINISHES is recorded, so the next flash dialog knows an
        # SD card has this image on it and ticks "Only the boot menu" for it -
        # and for no image that never got there (PAD-145).  The identity is
        # read now, before the write, while nothing else can change the file.
        from .core.rawdevice import menu_identity_digest
        try:
            digest = menu_identity_digest(image_path)
        except Exception:
            digest = None       # no menu partition: nothing worth recording
        if digest is not None and not to_disk:
            def done_cb(success, summary, _done=done_cb):
                if success and not self._cancel_requested:
                    self.msg_queue.put(UiCallMsg(
                        lambda: self.window._remember_flashed_image(
                            image_path, digest=digest)))
                _done(success, summary)
        # ``menu_only`` goes only where it was asked for: Stern's is the one
        # factory that takes it, and handed to every brand's it was a
        # TypeError out of a plain JJP USB stick (PAD-138).
        extra = {"menu_only": True} if menu_only else {}
        # ``verify`` the same way: only a plugin that offers "Skip verify"
        # (``flash_skip_verify``) takes it, and only when it was ticked.
        if not verify and getattr(mfr, "flash_skip_verify", False):
            extra["verify"] = False
        # ``keep_data`` likewise: only a plugin that offers it, only ticked
        if (keep_data and not menu_only
                and getattr(mfr, "flash_keep_data", False)):
            extra["keep_data"] = True
        if (full_check and verify and not to_disk
                and getattr(mfr, "flash_full_check", "")):
            extra["full_check"] = True
        if keep_network and not to_disk:
            extra["network_from"] = self.window.write_assets_var.get().strip()
        try:
            if to_disk:
                # ``disk_mode`` (item 124): "menu" = only the boot menu,
                # "image" = only image ``image`` from ``from_iso``; else all.
                # PAD-2232: the disk work in the elevated helper when this window has no Administrator
                from .core.elevated_pipeline import make_pipeline
                self.pipeline = make_pipeline(
                    mfr, "make_install_to_disk_pipeline", (image_path, device_path),
                    dict(menu_only=(disk_mode == "menu"),
                         image=(image if disk_mode == "image" else None),
                         from_iso=(from_iso if disk_mode == "image" else None)),
                    log_cb, phase_cb, progress_cb, done_cb)
            else:
                self.pipeline = mfr.make_flash_pipeline(
                    image_path, device_path, log_cb, phase_cb, progress_cb,
                    done_cb, **extra)
        except Exception:
            # Nothing started, so nothing will ever call done_cb - hand the
            # window back here, or it sits on a Cancel with nothing behind it
            # and pressing that only greys it out.
            self.pipeline = None
            self._active_mode = None
            self._current_run_is_direct_ssd = False
            self._flash_run_active = False
            self.window.set_running(False, mode="write")
            raise
        self._wire_pipeline(self.pipeline)
        run = self.pipeline.run
        if not menu_only:
            # PAD-1588: a card written whole loses the machine's settings, audits and high scores; a machine running
            # this game that answers on the network is backed up first (only reads; it says so in the log)
            from .core import machine_backups
            if machine_backups.auto_on(self._settings) and machine_backups.known():
                keep, mfr_key, pipe = machine_backups.keep_of(self._settings), mfr.key, self.pipeline

                def run():
                    try:
                        game = machine_backups.game_of_card(image_path, mfr_key)
                        if game:
                            machine_backups.before_write(game, keep, log_cb)
                    except Exception:                   # noqa: BLE001 - the write is never stopped by it
                        pass
                    pipe.run()
        threading.Thread(target=run, daemon=True).start()

    def _on_build_send_request(self, address):
        """PAD-1397: the Write tab's Send to machine - build to the Write tab's destination as usual, then send the
        fresh image's changes to the machine at *address* (chained from :meth:`_on_done`)."""
        self._start_write(chain_send=address)

    def _machine_going_off(self, address):
        """PAD-2601: the machine's smart plug is being switched off right now: nothing is sent to it. Nor while its
        house rules are switched (PAD-2777)."""
        rules = getattr(self.window.service("shellx"), "rules", None)
        busy = rules.switching(address) if rules is not None else ""
        if busy:
            messagebox.showwarning("House rules", "%s is being switched to other rules. Try again in a moment." % busy)
            return True
        power = getattr(self.window.service("shellx"), "power", None)
        name = power.going_off(address) if power is not None else ""
        if name:
            messagebox.showwarning("Switching off", "%s is being switched off. Switch it on first." % name)
        return bool(name)

    def _start_send(self, image_path, address, replace_menu_card=False, grow_first=False):
        """PAD-1397: send *image_path* to the machine at *address* over remote access (core/remote_send.py), as a
        run of its own: the log, the progress bar and the Write tab's Cancel.  *replace_menu_card*: a test card may
        replace the PAD multi-boot card the machine runs (the Test card tab asked, Simon 2026-11-26).
        *grow_first* (PAD-1915): the machine's game partition is grown into its SD card's unused room first."""
        from .core import remote_send
        if self.window._running:
            return
        if self._machine_going_off(address):
            return
        self._save_settings()
        self._active_mode = "write"
        self._cancel_requested = False
        self._send_active = True
        # PAD-1433: the Send's own chips (Connect / Compare / Send / Finish), in the footer whatever tab it was
        # started from; the next Write puts the build's back (_start_write -> _refresh_extract_phases)
        self.window.set_write_phases(remote_send.SEND_PHASES)
        self.window.show_phase_row("write", borrow=True)
        self.window.set_running(True, mode="write")
        self.window._set_footer(run_label="Sending")
        self.window.reset_steps(mode="write")
        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        from .core import machine_backups
        keep = machine_backups.keep_of(self._settings) if machine_backups.auto_on(self._settings) else None
        self.pipeline = remote_send.SendPipeline(image_path, address, log_cb, phase_cb, progress_cb, done_cb,
                                                 backup_keep=keep, replace_menu_card=replace_menu_card,
                                                 grow_first=grow_first)
        self._wire_pipeline(self.pipeline)              # PAD-2612: the machine that fills beside the bar
        threading.Thread(target=self.pipeline.run, daemon=True, name="pad-send").start()

    def _start_grow(self, address):
        """Simon (2026-11-22): grow the test card the machine at *address* runs to fill its SD card
        (core/testcard_grow.py), as a run of its own like a Send: the log, the progress bar, the footer's chips."""
        from .core import testcard_grow
        if self.window._running:
            return
        if self._machine_going_off(address):
            return
        self._save_settings()
        self._active_mode = "write"
        self._cancel_requested = False
        self._send_active = True
        self._send_kind = "grow"
        self.window.set_write_phases(testcard_grow.GROW_PHASES)
        self.window.show_phase_row("write", borrow=True)
        self.window.set_running(True, mode="write")
        self.window._set_footer(run_label="Growing")
        self.window.reset_steps(mode="write")
        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        self.pipeline = testcard_grow.GrowPipeline(address, log_cb, phase_cb, progress_cb, done_cb)
        threading.Thread(target=self.pipeline.run, daemon=True, name="pad-grow").start()

    def _start_read_card(self, device_path, image_path, logs=False):
        """Save a whole card into a raw image file (the inverse of a flash).

        The card + destination were collected and checked by the read-card
        dialog (``webui/tabs/extract.py``); this runs the read
        through the normal status area.  It reports as an *extract*: it reads
        a card into a file, so the Extract button is the run's Cancel and the
        Extract phase row carries its steps.

        *logs* (PAD-2689): only the machine's own logs, into the zip
        *image_path*."""
        from .core.pipeline_base import CardLogsPipeline
        mfr = self._current_mfr
        if mfr is None or not (mfr.capabilities.card_logs if logs
                               else mfr.capabilities.read_card_image):
            return

        self._save_settings()
        self._active_mode = "extract"
        self._read_card_active = True
        self._read_card_logs = logs
        # A raw-device read — the same proof that macOS Full Disk Access works
        # as a Direct-SD run, so a success dismisses that banner too.
        self._current_run_is_direct_ssd = True
        self._cancel_requested = False
        self.window.show_chained_phases(
            CardLogsPipeline.PHASES if logs
            else getattr(mfr, "read_card_phases", ()))
        self.window.set_running(True, mode="extract")
        self.window.reset_steps(mode="extract")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        if logs:
            self.pipeline = CardLogsPipeline(
                device_path, image_path, log_cb, phase_cb, progress_cb, done_cb,
                maker=mfr.key, keyfile=mfr.card_logs_keyfile(
                    self.window.extract_output_var.get().strip()))
        else:
            self.pipeline = mfr.make_read_card_pipeline(
                device_path, image_path, log_cb, phase_cb, progress_cb, done_cb)
        self._wire_pipeline(self.pipeline)
        threading.Thread(target=self.pipeline.run, daemon=True).start()

    # ------------------------------------------------------------------
    # Transcribe (CGC opt-in, faster-whisper)
    # ------------------------------------------------------------------

    def _start_transcribe(self, assets_dir_override=None,
                          outer_done_summary=None, outer_done_cb=None,
                          step_done_cb=None):
        """Run the transcribe pipeline.

        Called from ``_start_extract`` (chained) when the user ticked
        the auto-transcribe checkbox.  ``assets_dir_override`` is the
        Extract output dir (passed directly to bypass any race with
        the window's var); ``outer_done_summary`` + ``outer_done_cb`` let us
        defer the Extract's "Complete" modal until transcribe finishes
        so the user sees one terminal dialog instead of two.
        ``step_done_cb`` (Auto-name now, PAD-460) gets this run's own
        ``(success, summary)``; its caller owns the run state.
        """
        if not self._current_mfr.capabilities.transcribe:
            return
        if outer_done_cb is not None:
            if self._cancel_requested:        # cancelled upstream → don't chain
                outer_done_cb(False, outer_done_summary or "")
                return
        elif step_done_cb is None:
            self._cancel_requested = False     # standalone = a fresh run
        assets_dir = (assets_dir_override
                      or self.window.extract_output_var.get().strip()
                      or self.window.write_assets_var.get().strip())
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showerror(
                "Invalid Folder",
                f"Cannot run transcribe — folder not found:\n{assets_dir}")
            if outer_done_cb:
                outer_done_cb(True, outer_done_summary or "")
            elif step_done_cb:
                step_done_cb(False, f"Folder not found: {assets_dir}")
            return

        # Stay in extract mode so the status row keeps its labels.
        self._active_mode = "extract"
        # Only call set_running(True) when transcribe is the FIRST
        # action in the chain.  When it's chained after Extract
        # (outer_done_cb is set), the running state is already on and
        # calling it again would reset the elapsed timer to zero
        # mid-pipeline -- the user just saw Extract take 60s and now
        # the clock would say 00:00 again during transcribe.
        if outer_done_cb is None and step_done_cb is None:
            self.window.set_running(True, mode="extract")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        # Give Auto-transcribe its OWN status block: swap the phase row to the
        # transcribe step list ("Load model / Transcribe / Rename / Write CSV")
        # and let phase_cb drive it, instead of leaving the Extract row's last
        # chip stuck active.  (Runs on the UI loop -- chained via root.after,
        # standalone is a direct call -- so touching the window is safe.)
        self.window.show_chained_phases(
            getattr(self._current_mfr, "transcribe_phases", ()))

        # If we're chained, replace the normal done_cb with one that
        # merges transcribe's summary into the Extract summary and
        # delegates the final "Complete" modal to outer_done_cb.
        if step_done_cb is not None:
            done_cb = step_done_cb
        elif outer_done_cb is not None:
            head = (outer_done_summary or "").rstrip()
            def merged_done(transcribe_success, transcribe_summary):
                label = ("Auto-transcribe:" if transcribe_success
                         else "Auto-transcribe failed:")
                combined = f"{head}\n\n{label}\n{transcribe_summary}"
                # Extract already succeeded; surface that as success
                # even if transcribe failed (the asset folder is still
                # usable -- the user can re-tick and try again).
                outer_done_cb(True, combined)
            done_cb = merged_done

        # "Auto-name call-outs" is a single action = transcribe + rename, so
        # always rename (the callouts.csv is still written either way).
        # Model size follows the ⚙ menu's voice-recognition quality pick.
        self.pipeline = self._current_mfr.make_transcribe_pipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=True,
            model_size=self.window.voice_quality_var.get())
        # Keyed log lines (the model-download "... 340 / 1500 MB" counter
        # rewrites one line in place instead of appending every tick).
        if hasattr(self.pipeline, "set_log_line_cb"):
            self.pipeline.set_log_line_cb(self._post_log_line)
        threading.Thread(target=self.pipeline.run, daemon=True).start()

    def _maybe_wrap_done_for_music_id(self, original_done_cb, output_path):
        """If the music-ID checkbox is on AND the active mfr supports it, wrap
        done_cb so a successful Extract (then transcribe) chains the online
        AcoustID lookup.  Otherwise return done_cb unchanged."""
        if not getattr(self._current_mfr.capabilities, "music_id", False):
            return original_done_cb
        if not getattr(self.window, "music_id_var", None):
            return original_done_cb
        if not self.window.music_id_var.get():
            return original_done_cb
        if not self._extract_will_produce_audio():
            return original_done_cb

        def wrapped(success, summary):
            if self._cancel_requested or not success:
                original_done_cb(success, summary)
                return
            self.msg_queue.put(LogMsg(
                "Chaining online music identification...", "info"))
            self.root.after(0, lambda: self._start_music_id(
                assets_dir_override=output_path,
                outer_done_summary=summary,
                outer_done_cb=original_done_cb,
            ))
        return wrapped

    def _start_music_id(self, assets_dir_override=None,
                        outer_done_summary=None, outer_done_cb=None,
                        step_done_cb=None):
        """Run the online music-ID pipeline (chained after a successful
        Extract/transcribe).  Mirrors ``_start_transcribe``."""
        if not self._current_mfr.capabilities.music_id:
            return
        if outer_done_cb is not None:
            if self._cancel_requested:        # cancelled upstream → don't chain
                outer_done_cb(False, outer_done_summary or "")
                return
        elif step_done_cb is None:
            self._cancel_requested = False     # standalone = a fresh run
        assets_dir = (assets_dir_override
                      or self.window.extract_output_var.get().strip()
                      or self.window.write_assets_var.get().strip())
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showerror(
                "Invalid Folder",
                f"Cannot identify music — folder not found:\n{assets_dir}")
            if outer_done_cb:
                outer_done_cb(True, outer_done_summary or "")
            elif step_done_cb:
                step_done_cb(False, f"Folder not found: {assets_dir}")
            return

        self._active_mode = "extract"
        if outer_done_cb is None and step_done_cb is None:
            self.window.set_running(True, mode="extract")

        log_cb, phase_cb, progress_cb, done_cb = self._make_callbacks()
        # Music-ID gets its OWN status block ("Scan / Identify / Write CSV"),
        # swapping the phase row + driving it with phase_cb (same hand-off rules
        # as _start_transcribe -- this runs on the main thread).
        self.window.show_chained_phases(
            getattr(self._current_mfr, "music_id_phases", ()))

        if step_done_cb is not None:
            done_cb = step_done_cb
        elif outer_done_cb is not None:
            head = (outer_done_summary or "").rstrip()

            def merged_done(ok, summary):
                label = "Music ID:" if ok else "Music ID failed:"
                outer_done_cb(True, f"{head}\n\n{label}\n{summary}")
            done_cb = merged_done

        self.pipeline = self._current_mfr.make_music_id_pipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=True)
        threading.Thread(target=self.pipeline.run, daemon=True).start()

    # ------------------------------------------------------------------
    # Auto-name now (PAD-460)
    # ------------------------------------------------------------------

    def _start_autoname(self):
        """The Extract tab's Auto-name now: the ticked Auto-name options
        (call-outs, then music) over the sounds an earlier extract left in the
        project folder, with no new extract.  A tester had extracted without
        them and the only way to name the sounds afterwards was extracting
        again.  Call-outs use the quality picked beside the option; files
        already named keep their names, so a second run names only what the
        first one missed (the transcribe summary's "run it again" advice)."""
        mfr = self._current_mfr
        caps = mfr.capabilities if mfr is not None else None
        steps = []
        if (getattr(caps, "transcribe", False)
                and self.window.transcribe_var.get()):
            steps.append(("Auto-name call-outs", self._start_transcribe))
        if (getattr(caps, "music_id", False)
                and self.window.music_id_var.get()):
            steps.append(("Auto-name music", self._start_music_id))
        if not steps or self.window._is_running():
            return
        folder = self.window.extract_output_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showerror("Invalid Folder",
                                 f"Project folder not found:\n{folder}")
            return
        folder = os.path.normpath(folder)
        self._active_mode = "extract"
        self._autoname_active = True
        self._cancel_requested = False
        self.window.set_running(True, mode="extract")
        self.window.append_log(
            "Auto-naming the sounds already in %s..." % folder, "info")
        done_cb = self._make_callbacks()[3]
        results = []

        def run(i):
            if i == len(steps) or self._cancel_requested:
                ok = bool(results) and all(r[0] for r in results)
                done_cb(ok, "\n\n".join(r[1] for r in results))
                return
            label, start = steps[i]

            def step_done(ok, summary):
                # from the step's worker thread: hop to the UI loop
                results.append((ok, "%s%s:\n%s" % (
                    label, "" if ok else " failed", summary)))
                self.root.after(0, lambda: run(i + 1))
            start(assets_dir_override=folder, step_done_cb=step_done)

        run(0)

    # ------------------------------------------------------------------
    # Apply delta
    # ------------------------------------------------------------------

    def _start_apply_delta(self):
        if not self._current_mfr.capabilities.apply_delta:
            return

        assets_dir = self.window.write_assets_var.get().strip()
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showwarning(
                "Missing Assets Folder",
                "Pick the extracted assets folder on the Write tab first.")
            return

        primary_ext = (self._current_mfr.input_spec.extensions[0].lower()
                       if self._current_mfr.input_spec.extensions else "")
        delta_path = filedialog.askopenfilename(
            title=f"Select delta {primary_ext or 'file'} to apply on top",
            filetypes=[(self._current_mfr.input_spec.label,
                        " ".join(f"*{e}" for e in
                                 self._current_mfr.input_spec.extensions)
                        or "*.*"),
                       ("All files", "*.*")],
        )
        if not delta_path:
            return

        if not messagebox.askyesno(
            "Apply Delta",
            f"Overlay\n  {os.path.basename(delta_path)}\n"
            f"on top of\n  {assets_dir}\n\n"
            f"Files in the delta will overwrite matching files in the "
            f"folder, and new files will be added.\n\nContinue?"
        ):
            return
        if not App._keep_first(self, assets_dir):
            return

        self.window.append_log(
            f"Applying delta: {os.path.basename(delta_path)}", "info")

        mfr = self._current_mfr

        def _run():
            from .core import title_modes, version_modes
            try:
                home = title_modes.title_of(mfr, assets_dir)    # the modes' version, before the files change
            except Exception:                                   # noqa: BLE001
                home = None
            try:
                overwritten, added, _total = mfr.apply_delta(
                    assets_dir, delta_path,
                    log_cb=lambda t, l="info": self.msg_queue.put(LogMsg(t, l)),
                    progress_cb=lambda c, t, d="": self.msg_queue.put(
                        ProgressMsg(c, t, d)),
                )
                summary = (f"Delta applied:\n\n"
                           f"  {added} new file(s)\n"
                           f"  {overwritten} overwritten")
                if home is not None:
                    moved = version_modes.carry(version_modes.plan_homes(
                        home, lambda: title_modes.title_of(mfr, assets_dir)))
                    if moved["state"] != "same":
                        for level, line in moved["lines"]:
                            self.msg_queue.put(LogMsg(line, level))
                    if moved["moved"]:
                        summary += ("\n\nYour modes were copied to the new "
                                    "version: %s." % ", ".join(moved["moved"]))
                self.root.after(0, lambda: messagebox.showinfo(
                    "Delta Applied", summary))
            except Exception as e:
                self.msg_queue.put(LogMsg(f"Apply delta failed: {e}", "error"))
                self.root.after(0, lambda e=e: messagebox.showerror(
                    "Apply Delta Failed", str(e)))

        threading.Thread(target=_run, daemon=True).start()

    # ------------------------------------------------------------------
    # Mod pack
    # ------------------------------------------------------------------

    def _start_export(self):
        if not self._current_mfr.capabilities.modpack:
            return

        assets_dir = self.window.write_assets_var.get().strip()
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showwarning("Missing Input",
                "Select an assets folder on the Write tab first.")
            return
        if self._extract_in_the_way(assets_dir):
            return
        if not os.path.isfile(os.path.join(assets_dir, ".checksums.md5")):
            messagebox.showerror("No Baseline Checksums",
                "No .checksums.md5 found.  Extract first.")
            return

        # Same trap as Build: assignments made against a different folder
        # than the one being exported would silently stay out of the pack.
        mismatches = self.window.replacement_folder_mismatches(assets_dir)
        if mismatches:
            recorded = recorded_replacement_counts(
                assets_dir, [kind for kind, _n, _f in mismatches])
            if not messagebox.askyesno(
                MISMATCH_TITLE,
                replacement_mismatch_message(assets_dir, mismatches, recorded,
                                             action="export")):
                return

        files, modes = self._pack_includes(assets_dir)
        if not files and not modes:
            messagebox.showwarning("Export Mod Pack", "Tick what to put in the pack first: "
                                   "Changed files and settings, Modes, or both.")
            return

        zip_path = filedialog.asksaveasfilename(
            title="Save Mod Pack As",
            defaultextension=".zip",
            initialdir=self.window.last_browse_dir("mod_pack"),
            initialfile=f"{self._current_mfr.key}_mod_pack.zip",
            filetypes=[("Zip files", "*.zip"), ("All files", "*.*")],
        )
        if not zip_path:
            return
        self.window.remember_browse_dir("mod_pack", zip_path)

        # PAD-2080: the movies / albums the clips were cut from, to leave those out
        sources = None
        if self._pack_own_media():
            sources = filedialog.askdirectory(
                title="Folder with the movies and music your clips came from",
                initialdir=self.window.last_browse_dir("own_media"))
            if not sources:
                return
            self.window.remember_browse_dir("own_media", sources)

        self.window.append_log("Exporting mod pack...", "info")
        if modes:
            # PAD-1408: with the modes the pack is a whole game (core.game_file)
            threading.Thread(target=self._share_game_worker,
                             args=(assets_dir, zip_path, files, sources,
                                   self._current_mfr, self._modes_card()), daemon=True).start()
            return
        threading.Thread(target=self._export_worker,
                         args=(assets_dir, zip_path, sources), daemon=True).start()

    def _export_worker(self, assets_dir, zip_path, sources=None):
        """Worker-thread body of Export Mod Pack.

        Replace-tab assignments materialize on disk only at build time, so
        the export must stage them first — otherwise assigning replacements
        and exporting straight away (no build in between) fails with "No
        modified files found" even though the Write preview lists them all
        as Pending."""
        try:
            pend_a = self._stage_pending_audio(assets_dir)
            pend_v = self._stage_pending_video(assets_dir)
            pend_i = self._stage_pending_image(assets_dir)
            pending = pend_a[0] + pend_v[0] + pend_i[0]
            staged = pend_a[1] + pend_v[1] + pend_i[1]
            failures = pend_a[2] + pend_v[2] + pend_i[2]
            if pending and not staged:
                raise ValueError(
                    f"None of your {pending} assigned replacement(s) "
                    f"could be applied, so the pack would not contain "
                    f"them.\n\n{self._failure_lines(failures)}\n\n"
                    f"{self._noop_stage_hint()}")
            n, path = modpack.export_mod_pack(
                assets_dir, zip_path,
                log_cb=lambda t, l="info": self.msg_queue.put(LogMsg(t, l)),
                progress_cb=lambda c, t, d="": self.msg_queue.put(
                    ProgressMsg(c, t, d)),
            )
            skipped = (f"\n\n{len(failures)} assigned replacement(s) "
                       f"couldn't be converted and are NOT in the pack "
                       f"(see the log)." if failures else "")
            own = self._strip_own_media(path, sources)
            self.msg_queue.put(LogMsg(
                f"Mod pack: {n} file(s) → {path}", "success"))
            self.root.after(0, lambda: messagebox.showinfo(
                "Export Complete",
                f"Mod pack saved to:\n{path}\n\n"
                f"Contains {n} modified file(s).{skipped}{own}"))
        except Exception as e:
            self.msg_queue.put(LogMsg(f"Export failed: {e}", "error"))
            self.root.after(0, lambda e=e: messagebox.showerror(
                "Export Failed", str(e)))

    def _start_import(self):
        if not self._current_mfr.capabilities.modpack:
            return

        assets_dir = self.window.write_assets_var.get().strip()
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showwarning("Missing Input",
                "Select an assets folder on the Write tab first.")
            return

        zip_path = filedialog.askopenfilename(
            title="Select Mod Pack ZIP",
            initialdir=self.window.last_browse_dir("mod_pack"),
            filetypes=[("Zip files", "*.zip"), ("All files", "*.*")],
        )
        if not zip_path:
            return
        self.window.remember_browse_dir("mod_pack", zip_path)
        self._import_pack_file(zip_path)

    def _import_pack_file(self, zip_path):
        """Import the pack at *zip_path* (picked by hand, or brought by the
        Mod library, PAD-2287) into the open project, asking first."""
        if not self._current_mfr.capabilities.modpack:
            return
        assets_dir = self.window.write_assets_var.get().strip()
        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showwarning("Missing Input",
                "Select an assets folder on the Write tab first.")
            return

        # Look inside the pack BEFORE asking, so the question can say what will
        # actually happen: a pack from another card matches almost nothing here,
        # and importing it anyway scattered 209 files that no build could use
        # (a tester).  Reading the zip index + the folder baseline can take a
        # moment on a NAS, so it happens off the UI thread.
        threading.Thread(
            target=self._import_inspect_worker,
            args=(zip_path, assets_dir), daemon=True).start()

    def _import_inspect_worker(self, zip_path, assets_dir):
        """Worker: work out what the pack would do here, then ask."""
        # PAD-1050: a file of modes (the Modes tab's Save to a file...) is not a
        # mod pack: judged as one, none of its files "belong to this extract"
        # and the box blamed the card
        # PAD-1408: a shared game holds a mod pack and more: load it whole
        from .core import game_file, own_media
        # PAD-2080: a pack that left out its movie / music clips: made from the owner's copy first
        ab = own_media.about(zip_path)
        if ab is not None:
            self.root.after(0, lambda: self._ask_own_media(zip_path, assets_dir, ab))
            return
        head = game_file.game_file_about(zip_path)
        if head is not None:
            # PAD-2363: the modes of the title this PC has its own version of, for the question
            clash = (game_file.title_clashes(zip_path, assets_dir, self._current_mfr, self._modes_card())
                     if head.get("title_modes") else [])
            self.root.after(0, lambda: self._confirm_load_game(
                zip_path, assets_dir, head, "Import Mod Pack", clash))
            return
        about = modpack.modes_file_about(zip_path)
        if about is not None:
            self.root.after(0, lambda: self._offer_modes_file(
                zip_path, about, "Import Mod Pack"))
            return
        # PAD-1053: nor is a file of co-op settings (the Modes tab's co-op Save...)
        from .plugins.stern import coop_play
        coop = coop_play.file_about(zip_path)
        if coop is not None:
            self.root.after(0, lambda: self._offer_modes_file(
                zip_path, {"coop": coop}, "Import Mod Pack"))
            return
        try:
            plan = modpack.inspect_mod_pack(
                zip_path, assets_dir, transfer=bool(getattr(
                    self._current_mfr.capabilities, "mod_transfer", False)))
        except Exception as e:
            self.msg_queue.put(LogMsg(f"Import failed: {e}", "error"))
            self.root.after(0, lambda e=e: messagebox.showerror(
                "Import Failed", str(e)))
            return
        self.root.after(0, lambda: self._confirm_import(
            zip_path, assets_dir, plan))

    def _ask_own_media(self, zip_path, assets_dir, ab):
        """PAD-2080, main thread: name the films / albums the pack's clips come from, ask for
        the folder with the owner's copies, and make the pack whole from them on a worker."""
        from .core import own_media
        srcs = "\n".join("  " + w for w in own_media.sources_words(ab))
        if not messagebox.askokcancel(
                "Import Mod Pack",
                "This pack leaves out %s, cut from:\n%s\n\nPick the folder with your own copy. It "
                "can be a different rip or format: PAD finds each clip in it and makes the file "
                "again." % (own_media.count_words(ab["names"]), srcs)):
            return
        folder = filedialog.askdirectory(
            title="Folder with your copy of the movies and music",
            initialdir=self.window.last_browse_dir("own_media"))
        if not folder:
            return
        self.window.remember_browse_dir("own_media", folder)
        self.window.append_log("Making the pack's clips from %s..." % folder, "info")
        threading.Thread(target=self._own_media_rebuild_worker,
                         args=(zip_path, assets_dir, folder), daemon=True).start()

    def _own_media_rebuild_worker(self, zip_path, assets_dir, folder):
        from .core import own_media
        log = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))      # noqa: E731
        scratch = pad_temp.mkdtemp(prefix="pad-ownmedia-")
        out = os.path.join(scratch, os.path.basename(zip_path))
        try:
            res = own_media.rebuild_zip(
                zip_path, out, [folder], log_cb=log,
                progress_cb=lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d)))
        except Exception as e:                                   # noqa: BLE001
            log("Import failed: %s" % e, "error")
            self.root.after(0, lambda e=e: messagebox.showerror("Import Failed", str(e)))
            return
        log("Made %d file(s) from your copy." % len(res.rebuilt), "success")
        if res.missing:
            for rel in res.missing:
                log("  not found in your copy: %s" % rel, "warning")
            need = ", ".join(res.needed) or "the pack maker's sources"
            text = ("%d of the pack's file(s) were not found in %s, so they are not imported "
                    "(the log names them). They come from %s. The rest of the pack is imported "
                    "as usual." % (len(res.missing), folder, need))
            self.root.after(0, lambda: messagebox.showwarning("Import Mod Pack", text))
        self._import_inspect_worker(out, assets_dir)

    def _offer_modes_file(self, path, about, where):
        """PAD-1050, main thread: ``path`` (a zip, or a folder one was unzipped
        into: :func:`modpack.modes_file_about`) is a file of modes picked on
        the Mod Pack tab. Say so, and load it on the Modes tab when asked.
        PAD-1053: ``about`` ``{"coop": coop_play.file_about(...)}`` is a zip of
        co-op settings instead."""
        is_zip = not about.get("folder")
        what = ("This zip is a file of modes, not a mod pack." if is_zip else
                "This folder holds a file of modes, unzipped, not an extract.")
        modes = None
        if hasattr(self.window, "service"):
            modes = self.window.service("modes")
            if modes is not None and not getattr(modes, "_visible", False):
                modes = None
        if about.get("coop") is not None:
            from .plugins.stern import coop_play
            text = ("This zip is a file of co-op settings, not a mod pack. %s\n\nCo-op settings are "
                    "loaded on the Modes tab, with Load... under Co-op play."
                    % coop_play.file_words(about["coop"]))
        else:
            text = "%s %s\n\nModes are loaded on the Modes tab, with Load from a file..." % (
                what, modpack.modes_file_words(about))
        if modes is None:
            messagebox.showinfo(where, text)
            return
        if not messagebox.askyesno(where, text + "\n\nLoad them into this project now?"):
            return
        src, scratch = path, None
        if not is_zip:
            scratch = pad_temp.mkdtemp(prefix="pad-modes-")
            src = os.path.join(scratch,
                               os.path.basename(os.path.normpath(path)) + ".zip")
        try:
            if scratch:
                try:
                    modpack.zip_modes_folder(about["folder"], src)
                except OSError as e:
                    messagebox.showerror(where, "Could not read the modes in %s: %s"
                                         % (path, e))
                    return
            self.window.select_tab("modes")
            modes.load_file(src)
        finally:
            # PAD-1596: the zip made of the folder was left in the temp folder
            # for good, one more on every load (load_file is done with it)
            if scratch:
                import shutil
                shutil.rmtree(scratch, ignore_errors=True)
                pad_temp.forget_owner(scratch)

    # -- PAD-1408: a mod pack with the modes: a whole game ----------------
    def _pack_includes(self, assets_dir):
        """PAD-1408: ``(files, modes)``: what Export Mod Pack... puts in the pack, from the
        tab's two boxes; modes only when the project has any (a Stern project's ``modes``). Another
        maker's are found on the export's worker (PAD-2363), which makes a plain pack without any."""
        def ticked(name):
            var = getattr(self.window, name, None)
            try:
                return True if var is None else bool(var.get())
            except Exception:                                    # noqa: BLE001
                return True
        files = ticked("pack_files_var")
        modes = ticked("pack_modes_var") and modpack.packs_modes(self._current_mfr)
        from .core import staged_modes
        if modes and not staged_modes.capability(self._current_mfr):
            try:
                modes = any(os.path.isdir(os.path.join(assets_dir, "modes", n))
                            for n in os.listdir(os.path.join(assets_dir, "modes")))
            except OSError:
                modes = False
            if not modes and not files:
                modes = True              # say "nothing to share" rather than "tick something"
        return files, modes

    def _pack_own_media(self):
        """PAD-2080: whether Export leaves out what was cut from a movie or an album."""
        var = getattr(self.window, "pack_own_media_var", None)
        try:
            return bool(var is not None and var.get())
        except Exception:                                        # noqa: BLE001
            return False

    def _strip_own_media(self, zip_path, sources):
        """PAD-2080, worker: take the media found in *sources* (a folder) out of the finished
        pack *zip_path*.  Returns the words the Export Complete box adds ("" when not asked)."""
        if not sources:
            return ""
        from .core import own_media
        log = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))      # noqa: E731
        log("Looking for the pack's videos, sounds and pictures in %s..." % sources)
        try:
            res = own_media.strip_zip(
                zip_path, [sources], log_cb=log,
                progress_cb=lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d)))
        except Exception as e:                                   # noqa: BLE001
            log("Could not leave out the movie and music clips: %s" % e, "error")
            return ("\n\nNothing was left out: %s The pack holds every file, as without the "
                    "tick." % (str(e).rstrip(".") + "."))
        for rel in res.left_out:
            log("  left out: %s" % rel)
        for rel in res.changed:
            log("  kept, changed after the cut: %s" % rel)
        changed = ""
        if res.changed:
            changed = (" %d file(s) you changed after cutting them (a caption, a color grade, "
                       "a new speed) stay in the pack as you made them." % len(res.changed))
        if not res.left_out:
            if res.changed:
                return ("\n\nNothing was left out.%s" % changed)
            return ("\n\nNone of the pack's videos, sounds or pictures were found in %s, so the "
                    "pack holds them all." % sources)
        names = ", ".join(s["name"] for s in res.sources[:3])
        more = " and %d more" % (len(res.sources) - 3) if len(res.sources) > 3 else ""
        missing = len(res.kept) - len(res.changed)
        return ("\n\nLeft out: %s, cut from %s%s. Whoever imports the pack picks their own "
                "copy, and PAD makes them from it.%s%s"
                % (own_media.count_words(res.left_out), names, more, changed,
                   " %d file(s) not found there are in the pack." % missing
                   if missing else ""))

    def _modes_card(self):
        """PAD-2363: the card or update picked now, the last thing asked which game the project is."""
        try:
            return (self.window.extract_input_var.get() or "").strip()
        except Exception:                                        # noqa: BLE001
            return ""

    def _share_game_worker(self, assets_dir, zip_path, files=True, sources=None, mfr=None, card=""):
        from .core import game_file, staged_modes, title_modes
        try:
            if files and staged_modes.capability(mfr):          # PAD-2363: no modes, then the plain pack
                home = title_modes.title_of(mfr, assets_dir, card)
                if home is None or not title_modes.files_of(home):
                    note = title_modes.unknown_title(mfr) if home is None else ""
                    if note:
                        self.msg_queue.put(LogMsg(note, "warning"))
                    self._export_worker(assets_dir, zip_path, sources)
                    return
            if files:     # as a plain pack: Replace-tab picks reach the disk at build time
                for stage in (self._stage_pending_audio, self._stage_pending_video,
                              self._stage_pending_image):
                    stage(assets_dir)
            name = os.path.splitext(os.path.basename(zip_path))[0]
            head = game_file.export_game(
                assets_dir, zip_path, name=name, files=files, mfr=mfr, source=card,
                log_cb=lambda t, l="info": self.msg_queue.put(LogMsg(t, l)),
                progress_cb=lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d)))
            n_stock = len(head.get("stock") or ())
            own = self._strip_own_media(zip_path, sources)
            stern = getattr(mfr, "key", "stern") == "stern"     # parity: only Stern's Multi-boot has Editions
            text = ("Mod pack saved to:\n%s\n\n%s\n\nNo file of the manufacturer's is in it%s: an "
                    "owner imports it into the project of their own card (Import Mod Pack...) and %s."
                    % (zip_path, game_file.game_file_words(head),
                       " (%d file(s) that are the card's own are taken from the owner's card "
                       "instead)" % n_stock if n_stock else "",
                       "writes it to their card, or builds it as an Edition beside the original on "
                       "the Multi-boot tab" if stern else "writes it on the Write tab")) + own
            self.msg_queue.put(LogMsg("Mod pack saved: %s" % zip_path, "success"))
            self.root.after(0, lambda: messagebox.showinfo("Export Complete", text))
        except Exception as e:                                   # noqa: BLE001
            self.msg_queue.put(LogMsg("Export failed: %s" % e, "error"))
            self.root.after(0, lambda e=e: messagebox.showerror("Export Failed", str(e)))

    def _confirm_load_game(self, zip_path, assets_dir, head, title, clash=()):
        """Main thread: say what a mod pack with modes holds, then import it on a worker. ``clash``:
        the modes the person has their own version of, which stay unless they say so."""
        from .core import game_file
        mfr, card, replace = self._current_mfr, self._modes_card(), False
        if clash:
            replace = messagebox.askyesnocancel(
                title, "%s\n\nYou already have your own version of these:\n\n%s\n\nReplace yours with the "
                "pack's?\n\nYes: the pack's take their place. A copy of yours goes in the project's Backups "
                "folder.\nNo: yours stay as they are, and the rest of the pack comes in.\nCancel: nothing is "
                "imported." % (game_file.game_file_words(head), "\n".join("  •  " + c for c in clash)))
            if replace is None:
                return
        elif not messagebox.askyesno(title, "%s\n\nImport it into this project?\n  %s\n\nA mode "
                                   "an earlier import of this pack brought is replaced; your own "
                                   "modes stay." % (game_file.game_file_words(head), assets_dir)):
            return
        if not App._keep_first(self, assets_dir):
            return
        self.window.append_log("Importing mod pack started: %s" % os.path.basename(zip_path), "info")

        def _run():
            try:
                res = game_file.import_game(
                    zip_path, assets_dir, mfr=mfr, source=card, replace_modes=bool(replace),
                    log_cb=lambda t, l="info": self.msg_queue.put(LogMsg(t, l)),
                    progress_cb=lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d)))
                self.msg_queue.put(UiCallMsg(self.window.reload_assets_tabs))
                modes = None
                if hasattr(self.window, "service"):
                    modes = self.window.service("modes")
                if modes is not None and hasattr(modes, "refresh"):
                    self.msg_queue.put(UiCallMsg(modes.refresh))
                lines = []
                if res["applied"]:
                    lines.append("%d changed file(s) of the card came in." % len(res["applied"]))
                if res["skipped"]:
                    lines.append("%d file(s) were skipped: this card has nothing they match "
                                 "(each is named in the log)." % len(res["skipped"]))
                if res["report"] is not None:
                    lines.append("Modes: %s" % res["report"].summary())
                lines += res["title_modes"]
                if res["objects"]:
                    lines.append("The maker's compiled code modes came too: a Write uses them "
                                 "while the code modes stay as they came.")
                if res["missing"]:
                    lines.append("%d file(s) the pack takes from the card are not on this card "
                                 "(named in the log)." % len(res["missing"]))
                stern = getattr(mfr, "key", "stern") == "stern"     # parity: only Stern's Multi-boot has Editions
                lines.append("Write it to your card on the Write tab, or build it as an Edition "
                             "beside the original on the Multi-boot tab." if stern
                             else "Write it on the Write tab.")
                self.msg_queue.put(LogMsg("Mod pack import completed.", "success"))
                self.root.after(0, lambda: messagebox.showinfo("Import Complete",
                                                               "\n\n".join(lines)))
            except Exception as e:                               # noqa: BLE001
                self.msg_queue.put(LogMsg("Import failed: %s" % e, "error"))
                self.root.after(0, lambda e=e: messagebox.showerror("Import Failed", str(e)))

        threading.Thread(target=_run, daemon=True).start()

    def _confirm_import(self, zip_path, assets_dir, plan):
        """Main thread: the import confirmation, spelling out the mismatch."""
        n_apply = len(plan["applicable"])
        n_all = len(plan["names"])
        # what the pack brings beside its files (Simon, 2026-11-20: a pack of themes alone was refused here as
        # "Nothing to Import", as one of random clips or music modes alone already was)
        extras = (plan.get("manifest") or {}).get("extras") or {}
        also = modpack.extras_words(extras)
        if not n_apply and not also:
            # PAD-1917: only a maker with the transfer panel is sent to it
            tail = ("Use \"Transfer Mods to New Version\" on the Mod Pack tab "
                    "to carry your mods between two different cards — it "
                    "matches them by what they are, not by where they sat."
                    if plan.get("transfer", True) else
                    "Files go back to the place they had in the pack, and "
                    "none of those places are in this extract.")
            messagebox.showerror(
                "Nothing to Import",
                "None of this pack's %d file(s) belong to this extract.\n\n"
                "The pack was built from %s and this folder was extracted "
                "from %s.\n\n%s"
                % (n_all, plan.get("pack_card") or "another card",
                   plan.get("here_card") or "a different card", tail))
            return
        lines = ["Extract mod pack into:\n  %s\n" % assets_dir]
        if not n_all:
            # a pack of attract items or settings alone never had any
            lines.append("The pack brings %s." % also)
        elif not n_apply:
            lines.append("The pack holds no files for this extract.")
        elif n_apply == n_all:
            lines.append("%d file(s) will be imported. Existing files with "
                         "the same names will be overwritten." % n_apply)
        else:
            lines.append("%d of the pack's %d file(s) will be imported; "
                         "existing files with the same names will be "
                         "overwritten." % (n_apply, n_all))
        if also and n_all:
            lines.append("It also brings %s." % also)
        if extras.get("attract_items"):
            # PAD-2287: a pack's attract items take the place of the project's
            from .plugins.stern import attract_items
            n_here = len(attract_items.load(assets_dir).items)
            if n_here:
                lines.append("They replace the %d attract item(s) this "
                             "project has now." % n_here)
        for level, text in modpack.mismatch_lines(plan):
            if level == "warning":
                lines.append(text)
        lines.append("Continue?")
        # "Details" lists the skipped files by name — the count on its own
        # told a tester nothing and he had to go hunting for them afterwards.
        if not self.window.ask_with_details(
                "Import Mod Pack", "\n\n".join(lines),
                modpack.skipped_rows(plan), "Details — skipped files"):
            return
        if not App._keep_first(self, assets_dir):
            return

        # "started" / "completed" bracket + a by-kind breakdown at the end —
        # a bare "Importing mod pack..." left the log unable to say whether
        # the import ever finished, and a bare file count didn't say what
        # kind of files came in (a tester).
        self.window.append_log(
            "Importing mod pack started: %s" % os.path.basename(zip_path),
            "info")

        def _run():
            try:
                res = modpack.import_mod_pack(
                    zip_path, assets_dir, plan=plan,
                    log_cb=lambda t, l="info": self.msg_queue.put(LogMsg(t, l)),
                    progress_cb=lambda c, t, d="": self.msg_queue.put(
                        ProgressMsg(c, t, d)),
                )
                names = res["applied"]
                n = len(names)
                kinds = modpack.kind_summary(names)
                skipped = len(res["skipped"])
                self.msg_queue.put(LogMsg(
                    f"Mod pack import completed: {n} file(s)"
                    + (f" — {kinds}" if kinds else "")
                    + (f"; {skipped} skipped (not part of this extract)."
                       if skipped else "."), "success"))
                # Re-scan the Replace tabs so the imported changes show up
                # immediately — without this the tabs keep the pre-import scan
                # ("0 slots changed") until a manual re-scan (a tester).  Same
                # refresh the mod-transfer flow does.
                #
                # Queued rather than root.after(0, ...): a direct main-loop hop
                # runs before the queue above it drains, so every "<tab> scan
                # started" line landed ABOVE the import's own "completed" line
                # and the import read as finishing after the scans it kicked
                # off — which is why a tester reported the dialog "never
                # kicked off any more scans" when it already had (batch 37).
                self.msg_queue.put(UiCallMsg(self.window.reload_assets_tabs))
                extra = ""
                if res["extras"].get("settings"):
                    extra += ("\n\n%d default setting(s) came across too — see "
                              "the Defaults tab."
                              % res["extras"]["settings"])
                if res["extras"].get("sound_modes"):
                    # PAD-494: the files sit in the project, the modes on
                    # the Audio tab's sounds
                    extra += ("\n\nMusic mode files for %d sound(s) came "
                              "across too — see Music modes on the Audio "
                              "tab." % res["extras"]["sound_modes"])
                if skipped:
                    extra += ("\n\n%d file(s) were skipped: this extract has "
                              "nothing they match. Each one is named in the "
                              "log." % skipped)
                if res["removed"]:
                    extra += ("\n%d left here by an earlier import were "
                              "removed." % len(res["removed"]))
                saved = res.get("card_saved") or []
                if saved:
                    extra += ("\n\nThe pack also carries %d file(s) replaced "
                              "on the card image itself (%s). An import can't "
                              "write those into a card, so your copies are in "
                              "the project's %s folder — Replace them from "
                              "there on the Partitions tab."
                              % (len(saved),
                                 modpack.describe_card_files(
                                     [{"path": p} for p, _ in saved]),
                                 modpack.IMPORTED_CARD_DIR))
                named = [c for c in res["card_files"]
                         if c.get("path") not in {p for p, _ in saved}]
                if named:
                    extra += ("\n\nThe pack's card also had %d file(s) "
                              "replaced on the card image itself (%s) that "
                              "the pack does not hold — redo them on the "
                              "Partitions tab."
                              % (len(named),
                                 modpack.describe_card_files(named)))
                attract_n = res["extras"].get("attract_items")
                if attract_n:                       # PAD-2287
                    extra += ("\n\nThe pack's attract items are in the "
                              "project too. See them on the Attract tab.")
                if not n and extra:
                    # a pack of settings or attract items alone: no file to
                    # count, no scan to wait for
                    self.root.after(0, lambda: messagebox.showinfo(
                        "Import Complete", extra.strip().replace(
                            " too", "", 1)))
                    return
                self.root.after(0, lambda: messagebox.showinfo(
                    "Import Complete",
                    f"Imported {n} file(s)"
                    + (f" ({kinds})" if kinds else "") + ".\n\n"
                    f"Audio, Video, Images and Text have each started a "
                    f"fresh scan of this folder so the imported changes "
                    f"show up — the log says when each one finishes."
                    + extra))
            except Exception as e:
                self.msg_queue.put(LogMsg(f"Import failed: {e}", "error"))
                self.root.after(0, lambda e=e: messagebox.showerror(
                    "Import Failed", str(e)))

        threading.Thread(target=_run, daemon=True).start()

    def _start_transfer_mods(self):
        """Pull the user's mods from the OLD extract folder onto the NEW one
        (both picked on the Mod Pack tab), reconciling layout changes.  Shows a
        reconciliation summary before applying, then re-scans so the transferred
        assignments appear on the Replace tabs."""
        if not getattr(self._current_mfr.capabilities, "mod_transfer", False):
            return
        source_dir = (self.window.transfer_src_var.get() or "").strip()
        target_dir = (self.window.transfer_dst_var.get() or "").strip()
        if not source_dir or not os.path.isdir(source_dir):
            messagebox.showwarning(
                "Pick the old extract",
                "Set 'Old extract' to the folder that has your mods (your "
                "previous version's extract).")
            return
        if not target_dir or not os.path.isdir(target_dir):
            messagebox.showwarning(
                "Pick the new extract",
                "Set 'New extract' to the NEW version's freshly-extracted "
                "folder (the one your mods move into).")
            return
        source_dir = os.path.normpath(source_dir)
        target_dir = os.path.normpath(target_dir)
        # PAD-1050: an unzipped file of modes is no extract; compared as one it
        # carried nothing and said only that nothing differed
        for folder in (source_dir, target_dir):
            about = modpack.modes_file_about(folder)
            if about is not None:
                self._offer_modes_file(folder, about, "Transfer Mods")
                return
        if os.path.normcase(source_dir) == os.path.normcase(target_dir):
            messagebox.showwarning(
                "Same folder",
                "The old and new extract folders are the same. Pick your "
                "previous version's extract as the old one.")
            return

        # Optional 3rd input: a stock extract of the OLD version.  Its presence
        # (not a modal) selects the accurate baseline route in the baked case.
        old_stock = (self.window.transfer_oldstock_var.get() or "").strip()
        if old_stock:
            old_stock = os.path.normpath(old_stock)
            if not os.path.isdir(old_stock):
                messagebox.showwarning(
                    "Old stock extract not found",
                    "The stock extract to compare against isn't a folder. "
                    "Fix the path, or clear it to compare directly.")
                return
            if os.path.normcase(old_stock) in (os.path.normcase(source_dir),
                                               os.path.normcase(target_dir)):
                messagebox.showwarning(
                    "Wrong folder",
                    "The stock extract to compare against must be a third "
                    "folder, not your old or new extract. Clear it to compare "
                    "your old extract straight against the new one.")
                return
        else:
            old_stock = None

        # 4th input: the new version's base card image the build patches onto.
        new_img = (self.window.transfer_newimg_var.get() or "").strip()
        if new_img:
            new_img = os.path.normpath(new_img)
            if not os.path.isfile(new_img):
                messagebox.showwarning(
                    "Base image not found",
                    "The 'New version card image (.raw)' isn't a file. Fix the "
                    "path or clear it — you can also set it later on the Write "
                    "tab.")
                return
        else:
            new_img = None
        self._transfer_old_stock = old_stock
        self._transfer_new_img = new_img

        if getattr(self, "_transfer_busy", False):
            messagebox.showinfo(
                "Comparison running",
                "A transfer comparison is already running — progress is in "
                "the log below.")
            return

        _show_trip(self, {"route": "transfer", "stage": "clear"})
        self.window.append_log(
            "Transfer: reading pending edits from %s ..." % source_dir, "info")
        self._transfer_worker(
            lambda: self._plan_with_modes(source_dir, target_dir),
            lambda plan: self._transfer_plan_ready(source_dir, target_dir,
                                                   plan),
            "Transfer failed",
            status="Transfer mods: reading the old extract…")

    def _version_layout(self, project):
        """How the open maker's extracts name their files (PAD-2364), or None on Stern Spike 2 / 3, whose versions
        are paired by what is inside the card."""
        ask = getattr(getattr(self, "_current_mfr", None), "version_layout", None)
        return ask(project) if ask is not None else None

    def _plan_with_modes(self, source_dir, target_dir):
        """The pending edits' transfer plan, with what becomes of the custom modes under ``modes`` on the makers that
        keep them per version of the game (worker thread)."""
        from .core import mod_transfer, version_file, version_modes
        layout = self._version_layout(source_dir)
        if layout is None:
            return mod_transfer.plan_transfer(source_dir, target_dir, log_cb=self._transfer_log_cb())
        plan = mod_transfer.plan_transfer(source_dir, target_dir, log_cb=self._transfer_log_cb(), layout=layout)
        new = getattr(self, "_transfer_new_img", None) or ""
        plan["modes"] = version_modes.plan(
            self._current_mfr, source_dir, target_dir, new,
            version_file.identify(self._current_mfr, new, target_dir)["version"] if new else "")
        return plan

    def _transfer_log_cb(self):
        """Worker-thread-safe logger for the transfer comparisons: lines land
        in the main log via the message queue, and each one is also the
        status line under the busy bar, so the footer says which step the
        comparison is on rather than only that something is running."""
        def _log(t, l="info"):
            self.msg_queue.put(LogMsg(t, l))
            self.msg_queue.put(UiCallMsg(
                lambda t=t: self._transfer_status(t)))
        return _log

    def _transfer_status(self, text):
        """Main thread: show *text* under the busy bar while a transfer step
        runs (never over a real extract or build, which own the footer)."""
        if (getattr(self, "_transfer_busy", False)
                and not self.window.is_running()):
            self.window.set_status(" ".join(str(text).split())[:200])

    def _transfer_worker(self, work, done, fail_title, status=None):
        """Run *work()* on a worker thread — the extract comparisons are
        minutes of file I/O on big or cloud-synced folders, so the UI must
        stay live and the log must keep moving — then continue with
        *done(result)* on the main thread.  One at a time via
        ``_transfer_busy``.

        While it runs the footer is busy (moving bar, "Working", the elapsed
        clock) with *status* under it, and the Mod Pack tab's Transfer button
        says it is working: it used to sit on the last job's 0% or 100%, so a
        user who didn't read the log took it for idle and clicked Transfer
        again (PAD-718)."""
        self._transfer_busy = True
        self._transfer_task(True, status or "Transfer mods: working…")

        def _finish(result):
            self._transfer_busy = False
            self._transfer_task(False)
            done(result)

        def _fail(e):
            self._transfer_busy = False
            self._transfer_task(False, "Transfer mods failed")
            messagebox.showerror(fail_title, "Couldn't finish:\n%s" % e)

        def _work():
            try:
                result = work()
            except Exception as e:
                self.msg_queue.put(LogMsg("Transfer step failed: %s" % e,
                                          "error"))
                self.root.after(0, _fail, e)
                return
            self.root.after(0, _finish, result)

        threading.Thread(target=_work, daemon=True).start()

    def _transfer_task(self, busy, status=None):
        """Footer + Mod Pack tab state for a transfer step (main thread)."""
        set_task = getattr(self.window, "set_task", None)
        if set_task is not None:
            set_task(busy, status)
        service = getattr(self.window, "service", None)
        tab = service("modpack") if service is not None else None
        if tab is not None:
            tab.set(transfer_busy=bool(busy))

    def _transfer_plan_ready(self, source_dir, target_dir, plan):
        """Main-thread continuation of _start_transfer_mods once the pending-
        edits plan is computed."""
        totals = plan["totals"]
        if totals["transfer"] == 0 and totals["flagged"] == 0:
            if (plan.get("modes") or {}).get("state") == "carry":
                # PAD-2364: only the custom modes are left to move; a stock extract asks for the baked mods first
                then = lambda: self._confirm_apply_transfer(source_dir, target_dir, plan)  # noqa: E731
                if getattr(self, "_transfer_old_stock", None) and not totals["dropped"]:
                    self._transfer_baked_mods(source_dir, target_dir, then=then)
                else:
                    then()
            elif totals["dropped"]:
                # The source HAS pending edits — they just have no home in the
                # new version.  Not the baked-in-mods case.
                App._transfer_trip(self, source_dir, target_dir, plan)("done")
                messagebox.showinfo(
                    "Nothing to transfer",
                    "That folder's edits have no matching slot or text in the "
                    "new version, so none of them can transfer.")
            else:
                self._transfer_baked_mods(source_dir, target_dir)
            return

        # A working folder usually holds BOTH: the mods baked into the card it
        # was extracted from, and the round of replacements assigned since.
        # This route carries only the second, because the first are the
        # folder's own baseline rather than edits.  That cost a modder a
        # fortnight of editions, and the way out used to be "go and make a
        # pristine extract of the old card", which needs the card (PAD-176).
        # So offer both passes here instead: the baked mods first, then this
        # plan on top, which wins on any slot they share.
        # Field 3 is the trigger, not a build record.  Recognising the source
        # card by the record beside it was too brittle to rely on: rename the
        # card, keep it on another drive, extract from the SD card itself or
        # build it with an older version, and there is no record to find: the
        # modder this was written for filled every field correctly and was
        # never asked (PAD-176, his screenshots).  A stock extract of the OLD
        # version has exactly one use, the baked-mod comparison, so a user who
        # supplies one is asking for those mods; the card's name is a nicety
        # on top of the question, not the reason to ask it.
        from .core.extract_source import built_card_source
        intro = None
        built = built_card_source(source_dir)
        stock_dir = getattr(self, "_transfer_old_stock", None)
        came_off = ('"%s"' % built if built
                    else "the card it was extracted from")
        if stock_dir and messagebox.askyesno(
                "Carry the baked-in mods too?",
                "This folder was extracted from %s, so anything already "
                "modded on that card is its starting point rather than a "
                "replacement, and only the %d replacement(s) assigned since "
                "would transfer.\n\n"
                "You gave a stock extract of the old version, which is what "
                "makes those baked-in mods findable.\n\n"
                "Yes: carry both. The baked-in mods are compared against that "
                "stock extract first (that takes a while), then this folder's "
                "own replacements go on top of them.\n\n"
                "No: carry only this folder's %d replacement(s)."
                % (came_off, totals["transfer"], totals["transfer"])):
            self.window.append_log(
                "Carrying both: the mods baked into %s first, then this "
                "folder's own replacements on top." % came_off, "info")
            self._transfer_baked_mods(
                source_dir, target_dir,
                then=lambda: self._confirm_apply_transfer(
                    source_dir, target_dir, plan,
                    intro=("Now this folder's own replacements, on top of the "
                           "baked-in mods just carried.")))
            return
        if built and not stock_dir:
            # Nothing to offer without field 3, so name it rather than leave
            # the folder's baked mods to go missing in silence.
            intro = (
                "Only this folder's own replacements transfer.\n\n"
                "It was extracted from \"%s\", a card this app built, so the "
                "mods already baked into that card are its starting point "
                "rather than replacements, and they are NOT included "
                "below.\n\n"
                "To carry those as well, fill \"Stock extract to compare "
                "against\" with a stock extract of this card's version (or of "
                "the new version) and run this again." % built)
            self.window.append_log(intro.replace("\n\n", "  "), "warning")
        self._confirm_apply_transfer(source_dir, target_dir, plan, intro=intro)

    def _transfer_baked_mods(self, modded_dir, target_dir, then=None):
        """Route the baked-in-mods case (old extract has no pending Replace
        edits — modded with another tool before it was extracted, or built by
        this app) using the optional 3rd field instead of a modal.  *then* is
        the pending-edits pass that follows when the folder has both
        (:meth:`_transfer_plan_ready`):

        * Stock extract of the OLD version provided → diff modded-vs-stock,
          then run the normal content-matched transfer with the STOCK extract
          as the source (its WAVs are the stock content the audio matching
          keys off).  Full fidelity — the only route that carries audio/text.
        * Field empty → diff the modded extract DIRECTLY against the new one.
          Filename-keyed images/videos transfer; audio/text can't be told
          apart from the factory's own version-to-version changes."""
        stock_dir = getattr(self, "_transfer_old_stock", None)
        if not stock_dir:
            self.window.append_log(
                "No stock extract to compare against, so the modded extract "
                "is compared straight against the new one.",
                "info")
            self._transfer_direct_diff(modded_dir, target_dir, then=then)
            return
        self.window.append_log(
            "Comparing against the stock extract, so only your own changes "
            "move, audio and text included.", "info")
        from .core import mod_transfer

        log_cb = self._transfer_log_cb()
        self.window.append_log(
            "Comparing the modded extract against the stock one. Progress "
            "below.", "info")

        def _work():
            # report_dir is the NEW extract: the project being built, which
            # already owns this run's project.log, so the full unpaired-text
            # list lands beside it instead of in a read-only source folder.
            layout = self._version_layout(modded_dir)
            if layout is not None:
                from .core import version_pairing
                diff = version_pairing.diff_baked(modded_dir, stock_dir, layout, log_cb=log_cb)
                return diff, (mod_transfer.plan_transfer(
                    stock_dir, target_dir, saved=diff["saved"], src_text_rows=diff["text_rows"], log_cb=log_cb,
                    layout=layout, edited=diff["edited"]) if _baked_count(diff) else None)
            diff = mod_transfer.diff_baked_mods(modded_dir, stock_dir,
                                                log_cb=log_cb,
                                                report_dir=target_dir)
            saved = diff["saved"]
            n_found = _baked_count(diff)
            plan = None
            if n_found:
                plan = mod_transfer.plan_transfer(
                    stock_dir, target_dir, saved=saved,
                    src_text_rows=diff["text_rows"], log_cb=log_cb)
            return diff, plan

        self._transfer_worker(
            _work,
            lambda res: self._baked_diff_ready(modded_dir, stock_dir,
                                               target_dir, res[0], res[1],
                                               then=then),
            "Compare failed")

    def _baked_diff_ready(self, modded_dir, stock_dir, target_dir, diff, plan,
                          then=None):
        """Main-thread continuation of the stock-baseline compare."""
        saved = {**{"audio": {}, "video": {}, "image": {}}, **diff["saved"]}
        n_found = _baked_count(diff)
        if not n_found or plan is None:
            messagebox.showinfo(
                "No differences found",
                "The two extracts have identical content — no baked-in mods "
                "were detected. Make sure the stock extract is the same code "
                "version, extracted with this same app version.")
            return _next_transfer_pass(then)

        paired = diff["notes"].get("paired_audio", 0)
        # Lined up by sound request (PAD-2252), a stock extract of another
        # version is expected, and its sounds were paired one by one.
        by_request = diff["notes"].get("audio_by_request")
        if (not by_request and paired >= 20
                and len(saved["audio"]) * 2 > paired):
            if not messagebox.askyesno(
                    "Same code version?",
                    "%d of %d sounds differ between the two extracts. That "
                    "many differences usually means the stock extract is a "
                    "DIFFERENT code version, not a real set of mods.\n\n"
                    "Continue anyway?"
                    % (len(saved["audio"]), paired)):
                return _next_transfer_pass(then)

        intro = ("Found %d baked-in mod(s): %d audio, %d video, %d image, "
                 "%d text."
                 % (n_found, len(saved["audio"]), len(saved["video"]),
                    len(saved["image"]), len(diff["text_rows"])))
        if diff.get("edited"):
            intro = intro[:-1] + ", %d other file(s)." % len(diff["edited"])
        if by_request:
            intro += ("\n\nThe stock extract is another version, so sounds were "
                      "lined up by the game's own sound requests. Changes the "
                      "factory made between the versions can show up here too. "
                      "Look over the list and leave out what isn't yours.")
            lost = diff["notes"].get("unpaired_audio", 0)
            if lost:
                intro += ("\n\n%d changed sound(s) couldn't be lined up with a "
                          "new sound and were left out. The log names them, so "
                          "you can redo any of yours by hand." % lost)
        # Say when part of the text couldn't be lined up between the two
        # extracts, so a low (or zero) text count isn't read as "no text mods"
        # (PAD-108 — the log line from diff_baked_mods says the same thing),
        # and point at the log, which now quotes each skipped string (PAD-118:
        # "showing part of the text not matched would be helpful in
        # understanding if it was something important").
        unpaired = (diff["notes"].get("unpaired_text", 0)
                    + diff["notes"].get("skipped_text_assets", 0))
        if unpaired:
            intro += ("\n\n%d string(s) couldn't be lined up between the two "
                      "extracts and were skipped — the count "
                      "above is only what could be compared.  The log quotes "
                      "every one of them, so you can see whether any are "
                      "yours.  Extracting both folders with this "
                      "same app version lines them up." % unpaired)
        self._confirm_apply_transfer(stock_dir, target_dir, plan,
                                     src_saved=saved, intro=intro,
                                     source_label=modded_dir, then=then)

    def _transfer_direct_diff(self, modded_dir, target_dir, then=None):
        """No-baseline route: diff the modded old extract directly against the
        new one.  Videos pair by on-card path, images by rel; audio/text can't
        be attributed without a baseline — heads-up notes surface what this
        route can't carry.  The comparison runs on a worker thread with
        progress in the log."""
        from .core import mod_transfer

        log_cb = self._transfer_log_cb()
        layout = self._version_layout(modded_dir)
        if layout is not None:
            self._transfer_direct_named(modded_dir, target_dir, layout, then)
            return
        self.window.append_log(
            "Comparing the old (modded) extract directly against the new one "
            "— progress below; large folders take a while.", "info")
        self._transfer_worker(
            lambda: mod_transfer.plan_direct_diff(modded_dir, target_dir,
                                                  log_cb=log_cb),
            lambda plan: self._direct_diff_ready(modded_dir, target_dir,
                                                 plan, then=then),
            "Compare failed")

    def _transfer_direct_named(self, modded_dir, target_dir, layout, then):
        """:meth:`_transfer_direct_diff` for the makers whose versions pair by file name (PAD-2364): the sounds, videos
        and pictures whose real name both versions have and whose content differs. A difference can be the maker's own
        change, so the question says how to tell them apart."""
        from .core import mod_transfer, version_pairing
        self.window.append_log(
            "Comparing the old extract straight against the new one. Large folders take a while.", "info")

        def work():
            diff = version_pairing.diff_baked(modded_dir, target_dir, layout, same_version=False,
                                              log_cb=self._transfer_log_cb())
            return diff, (mod_transfer.plan_transfer(
                target_dir, target_dir, saved=diff["saved"], src_text_rows=[], layout=layout, edited={})
                if _baked_count(diff) else None)

        def ready(got):
            diff, plan = got
            hint = ("To move only your own changes, with text and settings, fill \"Stock extract to compare against\" "
                    "with an unmodified extract of the old version.")
            if plan is None:
                messagebox.showinfo("No differences found", "No sound, video or picture with the same name differs "
                                    "between the two extracts.\n\n" + hint)
                return _next_transfer_pass(then)
            self.window.append_log(hint, "warning")
            self._confirm_apply_transfer(
                target_dir, target_dir, plan, src_saved=diff["saved"], source_label=modded_dir, then=then,
                intro="These files differ between the old and the new version. Some may be the maker's own changes, and "
                      "carrying those puts the old version's files back.\n\n" + hint)
        self._transfer_worker(work, ready, "Compare failed")

    def _direct_diff_ready(self, modded_dir, target_dir, plan, then=None):
        """Main-thread continuation of the no-baseline compare."""
        notes = plan["notes"]
        caveats = []
        # PAD-2252: with both extracts' sound request tables the changed
        # sounds were lined up by request and carried, not just counted.
        by_request = notes.get("audio_by_request")
        if notes["audio_unmatched"] and by_request:
            caveats.append(
                "%d changed sound(s) couldn't be lined up with a new sound and "
                "were left out. The log names them, so you can redo any of "
                "yours by hand." % notes["audio_unmatched"])
        elif notes["audio_unmatched"]:
            caveats.append(
                "%d old sound(s) have no identical sound in the new version — "
                "factory changes, or audio mods this route can't carry "
                "(those need a stock old-version extract)."
                % notes["audio_unmatched"])
        if notes["text_unmatched"]:
            caveats.append(
                "%d old text string(s) aren't in the new version — factory "
                "changes, or text mods this route can't carry."
                % notes["text_unmatched"])
        if notes["video_old_only"] or notes["image_old_only"]:
            caveats.append(
                "%d old video(s) / %d old image(s) have no counterpart in "
                "the new version and were skipped."
                % (notes["video_old_only"], notes["image_old_only"]))

        # Say the route's hard limit in the LOG, not only in a modal that is
        # gone the moment it's answered.  The finished transfer reports "0
        # audio, 0 text" whatever the user modded, and with the reason living
        # only in a dismissed dialog that zero reads as a failure (PAD-107).
        if by_request:
            self.window.append_log(
                "Sounds were lined up by the game's own sound requests, so "
                "changed sounds carry too. Text won't: without a stock extract "
                "in field 3, a text change can't be told apart from the "
                "factory's own.", "warning")
        else:
            self.window.append_log(
                "No stock old-version extract, so this compare can carry images "
                "and video only: audio and text will transfer as 0 even if you "
                "modded them, because without that baseline a difference can't "
                "be told apart from the factory's own version-to-version "
                "changes.  To carry audio and text too, cancel and fill field 3 "
                "with a STOCK (unmodified) extract of the OLD version.",
                "warning")
        for line in caveats:
            self.window.append_log(line, "warning")

        if plan["totals"]["transfer"] == 0:
            if by_request:
                title = "No image, video or sound differences"
                body = "No image, video or sound differs between the two extracts."
            else:
                title = "No image or video differences"
                body = ("No same-named image or video differs between the two "
                        "extracts.")
            messagebox.showinfo(
                title, body + ("\n\n" + "\n".join(caveats) if caveats else ""))
            return _next_transfer_pass(then)

        n_vid = len(plan["video"]["matched"])
        n_img = len(plan["image"]["matched"])
        if by_request:
            intro = ("Found %d changed sound(s), %d differing video(s) and %d "
                     "differing image(s) between the old and new extracts."
                     % (len(plan["audio"]["remapped"]), n_vid, n_img))
        else:
            intro = ("Found %d differing video(s) and %d differing image(s) "
                     "between the old and new extracts." % (n_vid, n_img))
        # Without a same-version baseline a difference can be the FACTORY's own
        # between-version re-bake, not a mod.  Carrying those writes old-version
        # bytes over re-baked assets, which the newer game can count as content
        # mismatches (e.g. a "GAME VALIDATION ERROR" tech alert).  A real mod
        # rarely changes dozens of images, so escalate the caution when many do.
        if n_img >= 30:
            intro += ("\n\n%d images differ — that is a lot for a mod, and "
                      "usually means the factory re-baked images between the "
                      "two versions.  Transferring those puts old-version "
                      "content on the new card, which the game can flag.  For "
                      "an accurate transfer, cancel and fill field 3 (a STOCK, "
                      "unmodified extract of the SAME OLD version), which "
                      "carries ONLY your real mods." % n_img)
        else:
            intro += ("\nA difference can also be a factory change between "
                      "versions — after transferring, review the Replace tabs "
                      "and clear anything you didn't mod.")
        if caveats:
            intro += "\n\n" + "\n".join(caveats)
        self._confirm_apply_transfer(modded_dir, target_dir, plan,
                                     src_saved={}, intro=intro, then=then)

    def _transfer_trip(self, source_dir, target_dir, plan):
        """The Mod Pack page's drawing of one pass of Transfer mods: a function of its stage ("ready", "done",
        "gone") and, once it is written, what apply_transfer returned."""
        from .core import transfer_groups as TG
        tid = TG.new_id()
        if getattr(getattr(self, "window", None), "_show_trip", None) is None:
            return lambda *_a, **_k: None
        old, new = _trip_side(source_dir), _trip_side(target_dir)

        def show(stage, res=None, flagged=False, from_worker=False):
            if stage == "gone":
                return _show_trip(self, {"id": tid, "stage": "gone"}, from_worker)
            _show_trip(self, TG.trip(
                tid, "transfer", stage, old, new, plan, res, target=target_dir, include_flagged=flagged,
                modes=TG.modes_of(plan.get("modes"), (res or {}).get("mode_names"))), from_worker)
        return show

    def _confirm_apply_transfer(self, source_dir, target_dir, plan,
                                src_saved=None, intro=None, source_label=None,
                                then=None):
        """Shared tail of both transfer flows: summarize the plan, confirm,
        apply, and refresh the Replace tabs.

        *then* is the next pass of a two-pass run (:meth:`_transfer_plan_ready`
        carrying a folder's baked-in mods AND its own replacements).  It runs
        whether this pass was applied, found nothing or was declined — each
        pass is a separate decision, and turning the first one down is not a
        reason to drop the round the user actually asked for.  A failed apply
        stops the chain: that is an error, not an answer."""
        from .core import mod_transfer

        totals = plan["totals"]
        modes = plan.get("modes") or {}
        draw = App._transfer_trip(self, source_dir, target_dir, plan)
        for level, line in modes.get("lines") or ():
            self.window.append_log(line, level)
        if totals["transfer"] == 0 and totals["flagged"] == 0 and modes.get("state") != "carry":
            draw("done")
            messagebox.showinfo(
                "Nothing to transfer",
                "None of those mods have a matching slot or text in the new "
                "version, so nothing can transfer.")
            return _next_transfer_pass(then)

        # Name every mod that can't come across BEFORE the dialog opens, so
        # the list is waiting in the log whichever way the user answers.  The
        # dialog only has room for counts, which left a tester diffing the two
        # extracts by hand to find the handful that didn't make it.
        for level, line in mod_transfer.plan_detail_lines(plan):
            self.window.append_log(line, level)

        origin = source_label or source_dir
        prior_n = mod_transfer.prior_transfer_size(target_dir, origin)
        summary = self._format_transfer_summary(plan, prior_n)
        if intro:
            summary = intro + "\n\n" + summary
        draw("ready")
        if not messagebox.askyesno("Transfer mods?", summary):
            draw("gone")
            return _next_transfer_pass(then)

        include_flagged = False
        if totals["flagged"]:
            include_flagged = messagebox.askyesno(
                "Apply flagged audio too?",
                "%d audio slot(s) now hold a DIFFERENT sound in the new version "
                "(the index was reused). Applying these would put your "
                "replacement on a different sound than before.\n\n"
                "Apply them anyway?  (No = skip just those; recommended.)"
                % totals["flagged"])

        # On the worker too: copying a few hundred clips into the new extract
        # froze the window for as long as it took, with the footer still on
        # the last job's number.  A failed apply stops the chain (see above).
        if not App._keep_first(self, target_dir):
            draw("gone")
            return

        def _apply():
            try:
                return _write()
            except Exception:
                draw("gone", from_worker=True)
                raise

        def _write():
            if plan.get("pairing") is None:
                return mod_transfer.apply_transfer(
                    source_dir, target_dir, plan, include_flagged=include_flagged,
                    src_saved=src_saved, origin=origin)
            res = mod_transfer.apply_transfer(
                source_dir, target_dir, plan, include_flagged=include_flagged,
                src_saved=src_saved, origin=origin, layout=self._version_layout(source_dir))
            res["pairing"] = plan["pairing"]
            if modes.get("state") == "carry":
                from .core import version_modes
                got = version_modes.carry(modes)
                res["modes"], res["mode_names"] = len(got["moved"]), got["moved"]
                res["carry_lines"] = list(res.get("carry_lines") or ()) + got["lines"]
            return res

        def _written(res):
            draw("done", res, include_flagged)
            self._transfer_applied(source_dir, target_dir, res, source_label, then)

        self._transfer_worker(
            _apply,
            _written,
            "Couldn't write the transferred mods",
            status="Transfer mods: copying your mods into the new extract…")

    def _transfer_applied(self, source_dir, target_dir, res, source_label,
                          then):
        """Main-thread tail of :meth:`_confirm_apply_transfer` once the
        transferred mods are written."""
        from .core import mod_transfer
        tags_note = ("" if not res.get("group_tags")
                     else ", %d group name(s)" % res["group_tags"])
        if res.get("video_variants"):
            tags_note += (", %d slot(s) with random clips"
                          % res["video_variants"])
        if res.get("sound_modes"):
            tags_note += (", %d sound(s) with music mode files"
                          % res["sound_modes"])
        if res.get("defaults"):
            tags_note += ", %d staged default(s)" % res["defaults"]
        if res.get("modes"):
            tags_note += ", %d custom mode(s)" % res["modes"]
        tags_note += mod_transfer.carried_words(res).replace("; ", ", ")
        for level, line in res.get("carry_lines") or ():
            self.window.append_log(line, level)
        # An earlier transfer of the same mods onto this folder is replaced,
        # not added to — say so, and say it in the log as well as the dialog
        # (PAD-108: the run that fixes the first run's over-broad result must
        # be visibly the only one still staged).
        superseded_note = ""
        if res.get("superseded"):
            superseded_note = (
                "Replaced %d assignment(s) left on this folder by an earlier "
                "transfer of the same mods." % res["superseded"])
            self.window.append_log(superseded_note, "info")
        self.window.append_log(
            "Transferred mods from %s: %d audio, %d video, %d image, %d text%s."
            % (source_label or source_dir, res["audio"], res["video"],
               res["image"], res["text"], tags_note), "success")
        # Point the app at the new extract so the Replace tabs / Write show
        # the transferred assignments without a manual re-browse.
        cur = os.path.normpath((self.window.write_assets_var.get() or "")
                               .strip())
        moved_folder = os.path.normcase(cur) != os.path.normcase(target_dir)
        if moved_folder:
            self.window.write_assets_var.set(target_dir)

        # Wire the Write tab's base image to the NEW version's card image so
        # the build patches your mods onto the new firmware (and names the
        # output after it).  This is the step whose absence produced an
        # old-version-named build: the assets moved to the new version but the
        # base image stayed on the old one.
        new_img = getattr(self, "_transfer_new_img", None)
        wired_img = False
        if new_img and os.path.isfile(new_img):
            self.window.write_upd_var.set(new_img)
            wired_img = True
            self.window.append_log(
                "Write tab's base image set to %s — the build targets the new "
                "version." % os.path.basename(new_img), "info")
        self.window.reload_assets_tabs()

        # Spell out the exact next step, in the log (survives the dialog) and
        # on the panel's persistent next-step line.
        if wired_img:
            suffix = getattr(self._current_mfr, "write_output_suffix",
                             "-modified") or "-modified"
            stem, ext = os.path.splitext(os.path.basename(new_img))
            name = stem + suffix + ext
            if res.get("pairing"):          # PAD-2364: the name this maker's updater takes
                name = self._current_mfr.write_name_for(new_img, self._current_mfr.force_write_ext(name))
            next_step = (
                "Next: open the Write tab and click the build button. It will "
                "produce %s — your mods on the new version." % name)
        else:
            next_step = (
                "Next: open the Write tab, set 'Original' to the NEW version's "
                "%s, then build. (Tip: set field 4 here first "
                "and it wires that up for you.)" % self._new_file_words())
        self.window.append_log("Transfer complete. " + next_step, "success")
        if hasattr(self.window, "transfer_next_var"):
            self.window.transfer_next_var.set("✓ " + next_step)

        messagebox.showinfo(
            "Transfer complete",
            "Transferred: %d audio, %d video, %d image, %d text%s.\n\n"
            "%s%s%s\n\n%s"
            % (res["audio"], res["video"], res["image"], res["text"],
               tags_note,
               (superseded_note + "\n" if superseded_note else ""),
               ("The Mod Folder now points at the new extract.\n"
                if moved_folder else ""),
               ("The Write tab's base image is set to the new version.\n"
                if wired_img else ""),
               next_step))
        _next_transfer_pass(then)

    @staticmethod
    def _format_transfer_summary(plan, prior_n=0):
        a = plan["audio"]; v = plan["video"]; i = plan["image"]; t = plan["text"]
        flagged = len(a["flagged"])
        lines = ["Move your mods onto the new extract:", ""]
        lines.append("Audio:  %d matched, %d moved to a new index, "
                     "%d flagged, %d dropped"
                     % (len(a["matched"]), len(a["remapped"]),
                        len(a["flagged"]), len(a["dropped"])))
        lines.append("Video:  %d matched, %d dropped"
                     % (len(v["matched"]), len(v["dropped"])))
        vv = plan.get("video_variants") or {}
        if vv.get("matched") or vv.get("dropped"):
            # PAD-446: a slot's random clips go where its replacement would
            lines.append("Random clips:  %d slot(s) matched, %d dropped"
                         % (len(vv.get("matched", ())),
                            len(vv.get("dropped", ()))))
        sm = plan.get("sound_modes") or {}
        if any(sm.get(k) for k in ("matched", "remapped", "flagged", "dropped")):
            # PAD-494: a sound's music mode files go where its replacement would
            lines.append("Music modes:  %d sound(s) matched, %d moved to a new "
                         "index, %d flagged, %d dropped"
                         % (len(sm.get("matched", ())), len(sm.get("remapped", ())),
                            len(sm.get("flagged", ())), len(sm.get("dropped", ()))))
        lines.append("Image:  %d matched, %d dropped"
                     % (len(i["matched"]), len(i["dropped"])))
        lines.append("Text:   %d matched, %d dropped"
                     % (len(t["matched"]), len(t["dropped"])))
        e = plan.get("edited") or {}
        if e.get("matched") or e.get("dropped"):
            lines.append("Edited files:  %d carried, %d dropped"
                         % (len(e.get("matched", ())), len(e.get("dropped", ()))))
        m = plan.get("modes") or {}
        if m.get("state") == "carry":
            lines.append("Custom modes:  %d carried" % len(m["names"]))
        elif m.get("state") == "unknown":
            lines.append("Custom modes:  %d stay with the old version (the app can't run them on the new one yet)"
                         % len(m["names"]))
        g = plan.get("group_tags") or {}
        if g.get("matched") or g.get("dropped"):
            lines.append("Groups: %d renamed group name(s) carried, %d dropped"
                         % (len(g.get("matched", ())),
                            len(g.get("dropped", ()))))
        d = plan.get("defaults") or {}
        n_def = sum(len(v) for v in d.values())
        if n_def and plan.get("pairing"):
            lines.append("Defaults: %d staged setting(s) / high-score slot(s) carried, %d dropped"
                         % (n_def, len(plan.get("defaults_dropped") or ())))
        elif n_def:
            # Nothing to drop here: these are keyed by the firmware's own
            # names, and the build skips any the new image doesn't carry.
            lines.append("Defaults: %d staged setting(s) / high-score slot(s) "
                         "carried" % n_def)
        dropped = plan["totals"]["dropped"]
        if dropped:
            lines.append("")
            lines.append("%d edit(s) have no place in the new version and "
                         "will be skipped." % dropped)
        if dropped or flagged or a["remapped"]:
            lines.append("")
            lines.append("The log behind this dialog names them slot by slot "
                         "(what moved where, and what can't come across).")
        lines.append("")
        if prior_n:
            lines.append("This folder already holds %d assignment(s) from an "
                         "earlier transfer of the same mods — this run "
                         "REPLACES them, so only what it finds stays staged. "
                         "Edits you made yourself are kept. Proceed?"
                         % prior_n)
        else:
            lines.append("Your existing edits on the new extract are kept. "
                         "Proceed?")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Replace Audio / Video — auto-applied as part of Write (no manual step)
    # ------------------------------------------------------------------

    @staticmethod
    def _failure_lines(failures):
        """Bulleted per-file error list for the 'nothing could be applied'
        dialogs (capped so a huge batch doesn't overflow the messagebox)."""
        detail = "\n".join(f"  • {rel}: {err}" for rel, err in failures[:20])
        if len(failures) > 20:
            detail += f"\n  • ... and {len(failures) - 20} more"
        return detail

    @staticmethod
    def _noop_stage_hint():
        """Tail text for the 'nothing could be applied' dialogs.

        Historically this always blamed a missing ffmpeg, which sent users
        chasing "Install Missing" even when ffmpeg was present and the real
        reason (e.g. a re-encode timeout) was sitting in the per-file
        errors.  Only blame ffmpeg when it is actually missing."""
        from .core.audio import find_ffmpeg
        if not find_ffmpeg():
            return (
                "This is almost always a missing ffmpeg (every replacement "
                "is re-encoded to the game's exact format, which needs it). "
                " Click \"Install Missing\" above the tabs, restart, and "
                "try again.")
        return (
            "ffmpeg is installed, so this is NOT the usual missing-ffmpeg "
            "case — the per-file error(s) above say what actually went "
            "wrong.")

    # ------------------------------------------------------------------
    # One-click port: project + stock card image(s) -> built modded card(s)
    # ------------------------------------------------------------------

    def _start_port_mods(self):
        """Port the current project's mods onto one or more stock card images
        and build each, from a single confirmation — extract, transfer,
        stage, write, per target, unattended.  The manual version of this is
        four tabs of steps PER TARGET; a modder shipping a Pro and a Premium
        build in two soundtrack flavors walks it four times over."""
        if not getattr(self._current_mfr.capabilities, "mod_transfer", False):
            return
        project = ((self.window.write_assets_var.get() or "").strip()
                   or (self.window.transfer_src_var.get() or "").strip())
        if not project or not os.path.isdir(project):
            messagebox.showwarning(
                "No project folder",
                "Point the Write tab's assets folder (or the Transfer "
                "section's field 1) at the extract folder that holds your "
                "mods first.")
            return
        project = os.path.normpath(project)
        from .core import staged_changes, text_manifest
        saved = staged_changes.load(project)
        n_assign = sum(len(saved.get(k) or {})
                       for k in ("audio", "video", "image"))
        n_text = text_manifest.count_changed(project)
        # Direct file edits (no sidecar entry) still transfer — the matching
        # reads content, not just assignments — so this only warns when
        # NOTHING recorded is visible at all.
        if not n_assign and not n_text:
            if self._version_layout(project) is not None:
                pass            # PAD-2364: files edited in place and custom modes carry too; the chain says "none"
            elif not messagebox.askyesno(
                    "No staged mods found",
                    "This folder has no recorded Replace assignments and no "
                    "text edits. Edits made directly to the files still "
                    "transfer (they are found by content), but if this is "
                    "the wrong folder the port will build unmodified "
                    "cards.\n\nContinue with this folder?\n\n%s" % project):
                return
        got = self._port_targets()
        if not got:
            return
        raws, out_dir = got
        from .core import mod_port
        jobs = self._plan_ports(project, raws, out_dir)
        lines = []
        for job in jobs:
            fresh = ("" if mod_port.has_baseline(job["workspace"])
                     else "  (extracted first)")
            lines.append("%s%s\n    -> %s"
                         % (os.path.basename(job["raw"]), fresh,
                            os.path.relpath(job["output"], out_dir)))
        if self._version_layout(project) is not None:
            if not messagebox.askyesno(
                    "Port and build %d update(s)?" % len(jobs),
                    "Your changes in:\n    %s\n\nare carried onto:\n\n%s\n\nEverything lands in:\n    %s\n\n"
                    "A sound or picture whose original is gone from the new version is skipped. The log names each "
                    "one.\n\nStart?" % (project, "\n".join(lines), out_dir)):
                return
        elif not messagebox.askyesno(
                "Port + build %d card(s)?" % len(jobs),
                "Your mods in:\n    %s\n\nwill be transferred onto and "
                "built for:\n\n%s\n\nEverything lands in:\n    %s\n\nEach "
                "target is extracted once (an existing extract is reused), "
                "the transfer applies automatically (audio slots whose index "
                "now holds a different sound are skipped — the safe "
                "default), and every card builds unattended. Progress is in "
                "the log; Cancel stops after the current step.\n\nStart?"
                % (project, "\n".join(lines), out_dir)):
            return
        self._record_path_history(write_output=out_dir)
        self._save_settings()
        self._active_mode = "write"
        self._port_active = True
        self._port_words = ("Port", "Ported")
        self._cancel_requested = False
        self._chain_flash_after_build = None
        self._staging_failures = []
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")
        threading.Thread(target=self._run_port_chain, args=(project, jobs),
                         daemon=True).start()

    def _start_machine_update(self, mid, project, card, on_built=None, on_multi=None, raw=None, quiet=None):
        """PAD-1585: "Update to 1.0.1" on My machines - the machine's project
        carried onto Stern's newer build by the app, never by Stern's updater
        (which a card the app built refuses).  *raw* is the new stock card
        image, downloaded from Stern on My machines (PAD-2443); without it
        the owner points at one.  It must be the same game and a newer
        build.  Then the one-click port's chain for that one
        image (extract, transfer, stage, build), stopping after the transfer
        is planned to say what can NOT be carried
        (core/game_update.carry_report) before anything is built.  The new
        extract and the build go beside the project folder.
        *on_built(build, workspace, raw)* on the UI thread after a build.

        A MULTI-BOOT card (several images) is :meth:`_start_multiboot_update`:
        every image of that game on it, the rest left as they are;
        *on_multi(card, replaced, plan)* on the UI thread once the card is
        updated.

        PAD-2553: *quiet*, an overnight update's ``overnight.Run``, is told what the owner would be asked or shown."""
        from .core import game_update, mod_port
        if not getattr(self._current_mfr.capabilities, "mod_transfer", False):
            return False
        if self.window._running:
            messagebox.showinfo("Update", "Finish or cancel the current operation first.")
            return False
        layout = self._version_layout(project)
        if layout is not None:
            title = "The new version's %s, for this machine" % self._new_file_words()
        else:
            title = "The new card image from Stern, for this machine"
        raw = raw or filedialog.askopenfilename(
            title=title,
            initialdir=os.path.dirname(card) if card else None,
            filetypes=self._new_file_types())
        if not raw:
            return False
        raw = os.path.normpath(raw)
        if layout is not None:
            # a night's copy has not been looked at by itself: the file it was made from has
            if card and (bool(quiet.copy) if quiet is not None else self._file_is_multiboot(self._current_mfr, card)):
                return self._start_multiboot_update(card, raw, on_multi, self._current_mfr, quiet=quiet)
            return self._start_file_update(project, card, raw, on_built, quiet=quiet)
        if card and self._card_is_multiboot(card):
            return self._start_multiboot_update(card, raw, on_multi, quiet=quiet)
        try:
            old_label, new_label = game_update.check_new_card(card, raw)
        except game_update.UpdateRefused as e:
            if quiet is not None:
                raise
            messagebox.showwarning("Update", str(e))
            return False
        job = mod_port.plan_ports(project, [raw], os.path.dirname(os.path.abspath(project)))[0]
        # beside the project folder, named for it: the new build's extract is
        # the project going forward, next to the old one (never inside it,
        # and never shared by two projects of one folder)
        job.update(workspace=game_update.workspace_for(project, new_label), project=project)
        if quiet is not None:
            quiet.prepare(job)
            self._run_update_jobs([job], raw, new_label, quiet.ended, quiet=quiet)
            return True
        # PAD-2209: Yes makes the new project and builds the card; No makes
        # the project only, to be checked and built later from its Write tab
        answer = messagebox.askyesnocancel(
            "Update to %s?" % new_label,
            "This machine's project:\n    %s\n\nis carried onto %s%s:\n"
            "    %s\n\nThe new image is extracted first%s. Before anything "
            "is built you are told what can't be carried, and choose.\n\n"
            "The new project is made in:\n    %s\n\nThe card is built as:\n    %s\n\n"
            "Yes makes the new project and builds the card. No makes the new "
            "project only, so you can check it and build it later on its Write "
            "tab. Cancel stops here."
            % (project, new_label, (" (from %s)" % old_label) if old_label else "",
               raw, "" if not mod_port.has_baseline(job["workspace"])
               else " (an earlier extract of it is reused)", job["workspace"],
               job["output"]))
        if answer is None:
            return False
        job["build"] = bool(answer)
        self._run_update_jobs([job], raw, new_label, self._update_done(on_built))
        return True

    def _start_file_update(self, project, card, raw, on_built, quiet=None):
        """:meth:`_start_machine_update` for the makers whose new version is a file the machine's own updater takes
        (PAD-2364): the same game and newer, then the same chain, question and answers."""
        from .core import game_update, mod_port, version_file
        mfr = self._current_mfr
        try:
            old_label, new_label, version = version_file.check(mfr, project, card, raw)
        except game_update.UpdateRefused as e:
            if quiet is not None:
                raise
            messagebox.showwarning("Update", str(e))
            return False
        # a file that names no version still gets a folder of its own
        where = game_update.workspace_for(
            project, new_label if version else os.path.splitext(os.path.basename(raw))[0])
        job = version_file.port_jobs(mfr, project, [raw], os.path.dirname(os.path.abspath(project)), where)[0]
        job["project"] = project
        if quiet is not None:
            quiet.prepare(job)
            self._run_update_jobs([job], raw, new_label, quiet.ended, quiet=quiet)
            return True
        answer = messagebox.askyesnocancel(
            "Update to %s?" % new_label,
            "This machine's project:\n    %s\n\nis carried onto %s%s:\n    %s\n\nThe new version is extracted "
            "first%s. Before anything is built you are told what can't be carried, and choose.\n\n"
            "The new project is made in:\n    %s\n\nThe update is built as:\n    %s\n\n"
            "Yes makes the new project and builds the update. No makes the new project only, so you can check it and "
            "build it later on its Write tab. Cancel stops here."
            % (project, new_label, (" (from %s)" % old_label) if old_label else "", raw,
               " (an earlier extract of it is reused)" if mod_port.has_baseline(job["workspace"]) else "",
               job["workspace"], job["output"]))
        if answer is None:
            return False
        job["build"] = bool(answer)
        self._run_update_jobs([job], raw, new_label, self._update_done(on_built))
        return True

    def _new_file_words(self):
        """What the open maker's new version comes as: "card image (.raw)", "install ISO", "update file"..."""
        from .core import version_file
        if self._version_layout("") is None:
            return "card image (.raw)"
        return version_file.noun(self._current_mfr)

    def _new_file_types(self):
        from .core import version_file
        if self._version_layout("") is None:
            return [("Card images", "*.raw *.img *.bin"), ("All files", "*.*")]
        return version_file.file_types(self._current_mfr)

    def _plan_ports(self, project, raws, out_dir):
        from .core import mod_port, version_file
        if self._version_layout(project) is None:
            return mod_port.plan_ports(project, raws, out_dir)
        return version_file.port_jobs(self._current_mfr, project, raws, out_dir)

    @staticmethod
    def _update_done(on_built):
        """What an update's chain calls at its end: *on_built* for the one that was made."""
        def after(results):
            built = [j for j, st, _d in results if st == "ok"]
            if built and on_built is not None:
                j = built[0]
                if j.get("build", True):
                    on_built(j["output"], j["workspace"], j["raw"])
                else:
                    on_built(j["output"], j["workspace"], j["raw"], made_only=True)
        return after

    @staticmethod
    def _card_is_multiboot(card):
        """True when the card image *card* carries more than one game image."""
        try:
            from .plugins.stern import multiimage
            if len(multiimage.images_for_path(card)) > 1:
                return True
        except Exception:                               # noqa: BLE001
            pass
        from .core import game_update
        return game_update.spike3_multiboot(card)

    @staticmethod
    def _file_is_multiboot(mfr, path):
        """True when *path* is a multi-boot of a maker whose multi-boots My machines updates (PAD-2500), by what My
        machines read of it."""
        from .webui import multi_games
        return multi_games.updatable(mfr, path)

    def _update_gate(self, projects, raw, new_label, builds=None, quiet=None):
        """The question an update asks after each job's transfer is planned
        and before anything is applied or built (see _run_port_chain's
        *gate*): what can't be carried, the modes checked by shot name.
        *projects* maps each job's workspace to its project; *builds* each
        workspace to whether its card is built (PAD-2209: or the project only).
        *quiet* (PAD-2553) is told what can't be carried in place of the question."""
        from .core import game_update, mod_port, mod_transfer, transfer_groups
        mfr = self._current_mfr

        def gate(ws, plan, own=None):
            from .plugins.stern.mode_project import list_modes
            project = projects.get(ws)
            if own is not None:
                # PAD-2364: these makers' modes are planned with the rest, and the chain carries them
                report = game_update.carry_report(
                    plan, mod_transfer.plan_detail_lines(plan), new_label=new_label,
                    modes_left=[t for lv, t in own["lines"] if lv == "warning"],
                    modes=len(own["names"]) if own["state"] in ("carry", "same") else 0)
                if quiet is not None:
                    quiet.report(ws, report)
                    return None
                title, message = game_update.question(report, build=(builds or {}).get(ws, True))
                if not report["clean"] and not self._ask_on_ui(title, message):
                    raise mod_port.PortSkip("stopped before building: nothing was written")
                return None
            modes_line, blocked = "", False
            try:
                has_modes = bool(list_modes(project)[0])
            except Exception:                           # noqa: BLE001
                has_modes = False
            if has_modes and hasattr(mfr, "mode_news"):
                modes_line = mfr.mode_news(raw, project=project,
                                           cancel=lambda: self._cancel_requested)
                blocked = "can't run" in modes_line or "could not be read" in modes_line
            carry, modes_left = ([], []) if blocked else game_update.modes_check(project, ws)

            def post(ws2):
                return game_update.carry_modes(project, ws2, carry, log=lambda t, l="info":
                                               self.msg_queue.put(LogMsg(t, l)), told=post.told)
            # PAD-2476: what the page draws of the modes, set right by the copy's own report
            if blocked:
                left = [{"name": spec.name, "why": transfer_groups.NO_MODES} for _slug, spec in list_modes(project)[0]]
            else:
                left = [dict(zip(("name", "why"), t.replace("Mode ", "", 1).split(": ", 1))) for t in modes_left]
            post.modes = {"carried": len(carry), "left": left}
            post.not_built = {"carried": 0, "left": left + [
                {"name": slug, "why": "nothing else had a place on this card, so it was skipped"} for slug in carry]}

            def told(report):
                skipped = report.of("skipped")
                post.modes = {"carried": len(report.modes) - len(skipped),
                              "left": left + [{"name": m.name, "why": m.words} for m in skipped]}
                if quiet is not None:
                    quiet.more(ws, ["Mode %s: %s" % (m.name, m.words) for m in skipped])
            post.told = told

            report = game_update.carry_report(
                plan, mod_transfer.plan_detail_lines(plan), modes_line, blocked, new_label,
                modes_left=modes_left)
            if quiet is not None:
                quiet.report(ws, report)
                return post
            title, message = game_update.question(
                report, build=(builds or {}).get(ws, True))
            if report["clean"]:
                return post
            if len(projects) > 1:
                title = "%s (%s)" % (title, os.path.basename(os.path.normpath(project)))
            if not self._ask_on_ui(title, message):
                raise mod_port.PortSkip("stopped before building: nothing was written")
            return post
        return gate

    def _ask_on_ui(self, title, message):
        """messagebox.askyesno from a worker thread: asked on the UI loop,
        the worker waits for the answer."""
        box, done = {}, threading.Event()

        def _q():
            try:
                box["yes"] = messagebox.askyesno(title, message)
            finally:
                done.set()
        self.msg_queue.put(UiCallMsg(_q))
        done.wait()
        return bool(box.get("yes"))

    def _ask_wsl_restart(self, kind, distro, why):
        """A run's Linux did not start (core/wsl_rescue.rescue, on that run's worker): restart WSL?  A run nobody is
        watching is never asked, and WSL is never restarted without somebody's Yes: it stops everything in it."""
        from .core import prereq_launch
        for runner in (getattr(self, "builds", None), getattr(self, "overnight", None)):
            if runner is not None and (runner.owns_run() or runner.active):
                return False
        text = prereq_launch.run_restart_text(kind == "stuck", distro, why, extract=self._active_mode == "extract")
        return self._ask_on_ui("Restart WSL", text) and not self._cancel_requested

    def _run_update_jobs(self, jobs, raw, new_label, after, more=False, quiet=None):
        """Start the port chain for an update's *jobs* (each naming its own
        ``project``), the question asked per job; *after(results)* on the UI
        thread at the end. *more*: a multi-boot is still to be written after
        them, so their end is a log line, not a box that waits for an OK.
        *quiet*: an overnight update (PAD-2553), which nothing asks."""
        if quiet is not None:
            quiet.begin_run()
        gate = self._update_gate({j["workspace"]: j["project"] for j in jobs}, raw, new_label,
                                 builds={j["workspace"]: j.get("build", True) for j in jobs}, quiet=quiet)
        self._record_path_history(write_output=os.path.dirname(jobs[0]["output"]))
        self._save_settings()
        self._active_mode = "write"
        self._port_active = True
        self._port_words = ("Update", "Updated")
        self._port_more = more
        self._cancel_requested = False
        self._chain_flash_after_build = None
        self._staging_failures = []
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")
        threading.Thread(target=self._run_port_chain, args=(jobs[0]["project"], jobs),
                         kwargs={"gate": gate, "after": after, "quiet": quiet}, daemon=True).start()

    def _start_multiboot_update(self, card, raw, on_done=None, mfr=None, quiet=None):
        """PAD-1585: Update on a machine whose card is MULTI-BOOT.  The card is
        read into the Multi-boot tab (its layout, titles, pictures and the
        stores its settings and scores live in), and every row of the new
        image's game is planned (core/game_update.multiboot_plan): a build of
        a project the app still has is updated onto the new build the
        one-game way (its own question about what can't be carried), Stern's
        own image of that game becomes the new image as it is, and every
        other row - another game, a random card, a build made elsewhere - is
        left as it is.  The results go in with Replace image (each row keeps
        its place and its settings and scores) and the card is updated IN
        PLACE (only what changed is written; a compact card's shared files
        once).  *on_done(card, replaced, plan)* on the UI thread after.

        PAD-2500: *mfr* for a maker whose multi-boot is a file its own updater takes.  Jersey Jack's install ISO is
        changed in place too; the others are built again into a new folder beside the old file, so every game that
        stays needs its own file on this computer.

        PAD-2553: *quiet*, an overnight update's ``overnight.Run``: it is told how each step ends, nobody is asked."""
        from .core import game_update, mod_port, version_file
        panel = getattr(self.window, "_multiboot_panel", None)
        if panel is None or not hasattr(panel, "load_card"):
            messagebox.showwarning("Update", "The Multi-boot tab is not available, so this multi-boot "
                                   "card cannot be updated here.")
            return False
        if not panel.load_card(card):
            if quiet is not None:
                quiet.fail(getattr(panel, "_msg", "") or "The Multi-boot tab could not read the card")
            return False                                # the tab said why
        backend = panel._backend if mfr is not None else None
        thing = "multi-boot" if backend is not None else "card"
        try:
            self.window.select_tab("multiboot")
        except Exception:                               # noqa: BLE001
            pass
        say = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))

        def ui(fn):
            self.msg_queue.put(UiCallMsg(fn))

        def warn(text, refused=False):                  # UI thread
            if quiet is not None:
                quiet.fail(text, refused=refused)
            else:
                messagebox.showwarning("Update", text)

        def work():
            t0, norm = time.time(), os.path.normcase(os.path.normpath(card))
            busy_at = t0
            while time.time() - t0 < 1800:
                loaded = getattr(panel, "_loaded_card", "") or ""
                if not getattr(panel, "_busy", False) and loaded \
                        and os.path.normcase(os.path.normpath(loaded)) == norm:
                    break
                if getattr(panel, "_busy", False):
                    busy_at = time.time()
                elif quiet is not None and time.time() - busy_at > 20:      # it gave up, and only its tab says why
                    ui(lambda: warn(getattr(panel, "_msg", "") or "The Multi-boot tab could not read the card"))
                    return
                time.sleep(0.5)
            else:
                ui(lambda: warn("The Multi-boot tab did not finish reading %s, so nothing was changed." % card))
                return
            from .webui.multiboot_core import is_group
            rows = [(i, r.path, is_group(r)) for i, r in enumerate(panel._rows)]
            try:
                if backend is None:
                    new_label, plan = game_update.multiboot_plan(rows, raw)
                else:
                    from .webui.multiboot_core import repeats_allowed
                    new_label, plan = version_file.multiboot_plan(
                        mfr, rows, raw, repeats=repeats_allowed(backend), first_installed=backend.first_installed,
                        one_version=backend.one_version)
            except game_update.UpdateRefused as e:
                ui(lambda why=str(e): warn(why, refused=True))
                return
            names = {i: (panel._rows[i].title or os.path.basename(panel._rows[i].path or "")
                         or "image %d" % (i + 1)) for i, _p, _g in rows}
            jobs, stock = [], []
            for i, kind, what in plan:
                twin = next((j for j in jobs if j["project"] == what), None) if kind == "project" else None
                if twin is not None and backend is not None:
                    twin["rows"].append(i)              # the same build twice on it: made once, put in both places
                elif kind == "project":
                    folder, where = os.path.dirname(os.path.abspath(what)), game_update.workspace_for(what, new_label)
                    if backend is None:
                        job = mod_port.plan_ports(what, [raw], folder)[0]
                        job["workspace"] = where
                    else:
                        job = version_file.port_jobs(mfr, what, [raw], folder, where)[0]
                    job.update(project=what, row=i, rows=[i])
                    jobs.append(job)
                elif kind == "stock":
                    stock.append(i)
            lines = []
            for i, kind, what in plan:
                lines.append("  %s: %s" % (names[i], {
                    "project": "its project is carried onto %s (%s)" % (new_label, what),
                    "stock": "becomes %s%s%s" % ("Stern's " if backend is None else "", new_label, (
                        " (the app has no record of its release to check it is %s own: if it carries "
                        "changes of its own, they are not kept)" % ("Stern's" if backend is None else "the maker's"))
                        if what == "unchecked" else ""),
                }.get(kind, "stays as it is: " + what)))
            if not jobs and not stock and quiet is not None:
                ui(lambda: warn("Nothing on this %s is updated: %s"
                                % (thing, "; ".join(" ".join(s.split()) for s in lines)), refused=True))
                return
            if quiet is not None:
                # what the owner would have read in the question: a build of this game that stays behind
                quiet.more("", [s for s, (_i, kind, what) in zip(lines, plan) if what == "unchecked" or (
                    kind == "keep" and not what.startswith(("another game", "already ", "a random card", "the full game")))])
            if not jobs and not stock:
                ui(lambda: messagebox.showinfo("Update", "Nothing on this %s is updated:\n\n%s"
                                               % (thing, "\n".join(lines))))
                return
            if backend is not None:
                self._ask_file_multiboot(panel, card, raw, new_label, plan, names, lines, jobs, stock, on_done, ui, quiet)
                return
            first = any(i == 0 and kind in ("project", "stock") for i, kind, _w in plan)
            # a release laid out differently does not fit the card's partitions: that one is built again
            fresh = first and not game_update.release_fits_in_place(
                card, raw, "spike3" if game_update.spike3_multiboot(card)
                else (getattr(panel, "_loaded_info", None) or {}).get("layout"))
            how = ("a new card is then built beside the old one, because %s does not fit the old one's layout"
                   % new_label if fresh else
                   "the card is then updated in place: only what changed is written")
            if quiet is not None:
                try:
                    for job in jobs:
                        quiet.prepare(job)
                except game_update.UpdateRefused as e:
                    ui(lambda why=str(e): warn(why, refused=True))
                    return
            elif not self._ask_on_ui(
                    "Update the card to %s?" % new_label,
                    "%s is a multi-boot card. Each image of %s's game on it:\n\n%s\n\nThe images that change "
                    "go in with Replace image, so each keeps its place in the menu, its title, its picture "
                    "and its settings and high scores, and %s.\n\nStart?"
                    % (os.path.basename(card), new_label, "\n".join(lines), how)):
                return

            def finish(results):                        # UI thread
                if quiet is None:
                    put_in(results)
                elif not quiet.stopped(results):
                    from .core.build_queue import Answers
                    with compat.unattended(Answers()):
                        put_in(results)
                    quiet.watch(panel)

            def put_in(results):
                replaced = {j["row"]: j["output"] for j, st, _d in results if st == "ok"}
                for i in stock:
                    replaced[i] = raw
                failed = [names[j["row"]] for j, st, _d in results if st != "ok"]
                for i, path in sorted(replaced.items()):
                    panel.replace_image(path, i)
                if failed:
                    say("Not updated on the card (see above): %s." % ", ".join(failed), "warning")
                if quiet is not None:
                    quiet.more("", ["%s is not updated on the card: %s" % (names[j["row"]], detail or st)
                                    for j, st, detail in results if st != "ok"])
                if not replaced:
                    if quiet is not None:
                        warn("; ".join(detail for _j, _st, detail in results if detail),
                             refused=all(st == "skipped" for _j, st, _d in results))
                    return
                if 0 in replaced and fresh:
                    # The card's system partitions (kernel and rootfs) are the first image's. An update
                    # carries a new release's into them (PAD-2329), but not when that release is laid out
                    # differently (mkmulticard refuses it). So a fresh card, beside the old one, named for
                    # the build; the machine's settings and scores stay on the machine (Send keeps them, a
                    # card write keeps them with Keep the card's own settings)
                    stem = os.path.basename(card)
                    for ext in (".multi.raw", ".raw", ".img"):
                        if stem.lower().endswith(ext):
                            stem = stem[:-len(ext)]
                            break
                    out = os.path.join(os.path.dirname(card), "%s (%s).multi.raw" % (stem, new_label)) \
                        if quiet is None else quiet.fresh_name(new_label)
                    say("Building %s: %s does not fit the old card's layout." % (out, new_label), "info")
                    panel._out_var.set(out)
                    ok = panel._build_card(after=(lambda: on_done(out, replaced, plan)) if on_done else None)
                else:
                    say("Updating %s in place: %s." % (card, ", ".join(names[i] for i in sorted(replaced))),
                        "info")
                    ok = panel.update_card(after=(lambda: on_done(card, replaced, plan)) if on_done else None)
                if not ok:
                    # the tab refused before writing (its own words are in its status line)
                    if quiet is not None:
                        warn(getattr(panel, "_msg", "") or "The Multi-boot tab refused it")
                        return
                    messagebox.showwarning(
                        "Update", "The card was not updated: %s\n\nNothing on it was written. The updated "
                        "images are in the Multi-boot tab's list; fix what it says there, then update the "
                        "card from the tab." % (getattr(panel, "_msg", "") or "the Multi-boot tab refused it"))

            if jobs and quiet is not None:
                ui(lambda: warn("PAD was in use") if self.window._is_running()
                   else self._run_update_jobs(jobs, raw, new_label, finish, more=True, quiet=quiet))
            elif jobs:
                ui(lambda: self._run_update_jobs(jobs, raw, new_label, finish, more=True))
            else:
                ui(lambda: finish([]))

        threading.Thread(target=work, daemon=True).start()
        return True

    def _noting_project(self, done_cb, assets_dir, output_path):
        """*done_cb*, leaving beside a finished build the record of the project it was made from (PAD-2500). A maker
        whose builds are updated in place writes a fuller one itself."""
        if getattr(self._current_mfr, "supports_build_update", bool)():
            return done_cb

        def done(success, *a, **k):
            if success:
                from .core import build_record
                build_record.note_project(output_path, assets_dir)
            done_cb(success, *a, **k)
        return done

    def _ask_file_multiboot(self, panel, card, raw, new_label, plan, names, lines, jobs, stock, on_done, ui,
                            quiet=None):
        """The rest of :meth:`_start_multiboot_update` for the makers whose multi-boot is an install ISO or an update
        file (worker thread): what stops it, the question, then the projects, the swaps and the new file."""
        from .core import game_update
        from .webui.multiboot_core import row_paths
        backend = panel._backend
        thing = backend.out_noun
        moved = {i for i, kind, _w in plan if kind in ("project", "stock")}
        # these makers' other games are kept as their difference from the first one: a new first game needs every
        # game's own file, and a new other game needs the first one's. Said before the projects are built.
        # parity: Jersey Jack's and Dutch Pinball's hold each game whole, and Barrels of Fun's gets the first one back
        need = set()
        if backend.key in ("ap", "pb", "spooky", "bof"):
            need = set(range(len(panel._rows))) if 0 in moved else {0} if backend.key != "bof" else set()
        gone = ["  %s: %s" % (names[i], p or "its file was not recorded")
                for i, r in enumerate(panel._rows) if i in need - moved and not r.keep
                for p in row_paths(r) if not p or not os.path.isfile(p)]
        if gone and quiet is not None:
            ui(lambda: quiet.fail("This update needs these games' own files, and they are not on this computer: %s"
                                  % "; ".join(s.strip() for s in gone), refused=True))
            return
        if gone:
            ui(lambda: messagebox.showwarning(
                "Update", "This update needs these games' own files, and they are not on this computer:\n\n%s\n\nPut "
                "them back, or pick them again with Replace image on the Multi-boot tab.\n\nNothing was changed."
                % "\n".join(gone)))
            return
        how = "the %s is then changed in place: only what changed is written" % thing
        if backend.name_says_version:
            how += ". It gets a new name with a new version number"
        first = ("\n\nInstall %s on the machine before this %s: the first game is the version installed there."
                 % (new_label, thing)) if backend.first_installed and 0 in moved else ""
        if quiet is not None:
            try:
                for job in jobs:
                    quiet.prepare(job)
            except game_update.UpdateRefused as e:
                ui(lambda why=str(e): quiet.fail(why, refused=True))
                return
            quiet.note = first.strip()
        elif not self._ask_on_ui(
                "Update the multi-boot to %s?" % new_label,
                "%s is a multi-boot. Its games:\n\n%s\n\nEach game keeps its place in the menu, its title, its picture "
                "and its settings and high scores, and %s.%s\n\nStart?"
                % (os.path.basename(card), "\n".join(lines), how, first)):
            return

        def refused(what):
            if quiet is not None:
                quiet.fail(what or getattr(panel, "_msg", "") or "The Multi-boot tab refused it")
                return
            messagebox.showwarning(
                "Update", "The multi-boot was not updated: %s\n\nNothing in it was written. The updated games are in the "
                "Multi-boot tab's list; fix what it says there, then build it from the tab."
                % (what or getattr(panel, "_msg", "") or "the Multi-boot tab refused it"))

        def finish(results):                            # UI thread
            if quiet is None:
                put_in(results)
            elif not quiet.stopped(results):
                from .core.build_queue import Answers
                with compat.unattended(Answers()):
                    put_in(results)
                quiet.watch(panel)

        def put_in(results):
            replaced = {i: j["output"] for j, st, _d in results if st == "ok" for i in j["rows"]}
            replaced.update((i, raw) for i in stock)
            failed = [names[i] for j, st, _d in results if st != "ok" for i in j["rows"]]
            if failed:
                self.msg_queue.put(LogMsg("Not updated (see above): %s." % ", ".join(failed), "warning"))
            if quiet is not None:
                quiet.more("", ["%s is not updated: %s" % (names[i], detail or st)
                                for j, st, detail in results if st != "ok" for i in j["rows"]])
            if not replaced:
                if quiet is not None:
                    quiet.fail("; ".join(detail for _j, _st, detail in results if detail),
                               refused=all(st == "skipped" for _j, st, _d in results))
                return
            for i, path in sorted(replaced.items()):
                if not panel.replace_image(path, i):
                    refused(getattr(panel, "_msg", ""))
                    return
            self.msg_queue.put(LogMsg("Updating %s in place: %s." % (
                card, ", ".join(names[i] for i in sorted(replaced))), "info"))
            # an updated Dutch Pinball or Spooky file can have another name
            ok = panel.update_card(after=(lambda: on_done(getattr(panel, "_loaded_card", "") or card, replaced, plan))
                                   if on_done else None)
            if not ok:
                refused("")

        if jobs and quiet is not None:
            ui(lambda: quiet.fail("PAD was in use") if self.window._is_running()
               else self._run_update_jobs(jobs, raw, new_label, finish, more=True, quiet=quiet))
        elif jobs:
            ui(lambda: self._run_update_jobs(jobs, raw, new_label, finish, more=True))
        else:
            ui(lambda: finish([]))

    def _port_targets(self):
        """``(raws, out_dir)`` for the one-click port and What's new (PAD-1388):
        the Mod Pack form's "New card image(s)" and "Build into" fields, and
        the pickers only for what they leave empty.  ``None`` when cancelled
        or a picked image is missing."""
        w = self.window
        imgs_var = getattr(w, "port_imgs_var", None)
        out_var = getattr(w, "port_out_var", None)
        typed = ((imgs_var.get() if imgs_var is not None else "") or "")
        raws = [os.path.normpath(r.strip()) for r in typed.split(";")
                if r.strip()]
        if not raws:
            raws = filedialog.askopenfilenames(
                title=("New card image(s) to port onto — pick one or several"
                       if self._version_layout("") is None else
                       "The new version's %s. Pick one or several" % self._new_file_words()),
                filetypes=self._new_file_types())
            if not raws:
                return None
            raws = [os.path.normpath(r) for r in raws]
            if imgs_var is not None:
                imgs_var.set("; ".join(raws))
        gone = [r for r in raws if not os.path.isfile(r)]
        if gone:
            messagebox.showwarning(
                "Card image not found" if self._version_layout("") is None else "File not found",
                ("This card image isn't there:\n%s" if self._version_layout("") is None else
                 "This file isn't there:\n%s") % "\n".join(gone))
            return None
        if self._version_layout("") is not None:
            from .core import version_file
            why = version_file.other_games(
                self._current_mfr, (w.write_assets_var.get() or "").strip(),
                (w.write_upd_var.get() or "").strip(), raws)
            if why:
                messagebox.showwarning("Pick another file", why)
                return None
        other = self._port_other_generation(raws)
        if other:
            messagebox.showwarning("Card of another generation", other)
            return None
        out_dir = ((out_var.get() if out_var is not None else "") or "").strip()
        if not out_dir:
            out_dir = filedialog.askdirectory(
                title=("Folder for the built card image(s) — each card's "
                       "extract lands here too"
                       if self._version_layout("") is None else
                       "Folder for the new build and its extract"),
                initialdir=((self.window.write_output_var.get() or "").strip()
                            or os.path.dirname(raws[0])))
            if not out_dir:
                return None
            if out_var is not None:
                out_var.set(os.path.normpath(out_dir))
        return raws, os.path.normpath(out_dir)

    def _port_other_generation(self, raws):
        """Why *raws* can't be ported onto in this session, or ``""``: a
        Stern Spike 3 card picked while a Spike 2 project is open, or the
        other way round (PAD-1586).  The port extracts and builds every
        target with the open card's own pipelines, and a mod moves between
        builds of one generation, so another generation's card is refused
        here in words instead of failing half way through the chain."""
        era = getattr(self._current_mfr, "_era", None)
        # parity: every other maker's file is checked by version_file.other_games, by the game it holds
        if era not in ("spike2", "spike3"):
            return ""
        from .plugins.stern.mode_project import card_arch
        # parity: dispatch, each era has its own card architecture
        want = "a64" if era == "spike3" else "arm"
        try:
            odd = [r for r in raws if card_arch(r) != want]
        except Exception:                           # noqa: BLE001
            return ""
        if not odd:
            return ""
        # parity: dispatch, each era names the other generation
        this, that = (("Spike 3", "Spike 2") if era == "spike3"
                      else ("Spike 2", "Spike 3"))
        return ("This project is a Stern %s card's, and %s %s card "
                "image%s:\n\n%s\n\nMods move between builds of one "
                "generation: pick %s card images, or open a %s project to "
                "port onto %s cards."
                % (this, "this is a" if len(odd) == 1 else "these are",
                   that, "" if len(odd) == 1 else "s",
                   "\n".join(os.path.basename(r) for r in odd),
                   this, that, that))

    def _start_whats_new(self):
        """What's new in this version? (PAD-1388): extract each new card into
        the folder the port itself uses (so a port after it reuses that
        extract) and list what the new version adds, changes and drops
        against this project's version, plus whether this project's modes
        can run on it.  Nothing is transferred or built."""
        if not getattr(self._current_mfr.capabilities, "mod_transfer", False):
            return
        project = (self.window.write_assets_var.get() or "").strip()
        if not project or not os.path.isdir(project):
            messagebox.showwarning(
                "No project folder",
                "Open the project that holds your mods first (the Extract "
                "tab's project folder): the new version is compared with the "
                "version it was extracted from.")
            return
        got = self._port_targets()
        if not got:
            return
        raws, out_dir = got
        jobs = self._plan_ports(os.path.normpath(project), raws, out_dir)
        self._save_settings()
        self._active_mode = "write"
        self._port_active = True
        self._port_words = ("What's new", "Checked")
        self._cancel_requested = False
        self._chain_flash_after_build = None
        self._staging_failures = []
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")
        threading.Thread(target=self._run_whats_new,
                         args=(os.path.normpath(project), jobs),
                         daemon=True).start()

    def _record_extract_facts_shown(self, in_path, out_path, mfr, say):
        """DragonRR (2026-12-07, PLAN-progress-bar.md PR 2): :meth:`_record_extract_facts` after an Extract, shown in
        the footer as it goes ("Checking the card: its fingerprint 45%") - it reads the whole multi-GB card, and it
        used to run unseen after "Completed"."""
        post = lambda fn: self.msg_queue.put(UiCallMsg(fn))  # noqa: E731
        # the line the finished run left ("Completed at 5:15 PM") comes back after: read on the loop, once the
        # run's own end has written it (this thread starts while that end is still running)
        done_status = []

        def _start():
            done_status.append((self.window._footer() or {}).get("status") or "Ready")
            self.window.set_task(True, "Checking the card...")
        post(_start)
        try:
            self._record_extract_facts(
                in_path, out_path, mfr, say,
                status=lambda text: post(lambda: self.window.set_status(text)))
        finally:
            post(lambda: self.window.set_task(False, done_status[0] if done_status else "Ready"))

    def _record_extract_facts(self, in_path, out_path, mfr, say, status=None):
        """What a finished extract records about its card beside the project
        (worker thread: the probes open the multi-GB image): the card's own
        version in the sidecar (read from its update index, so version chips
        built on this extract are fact, not filename guesses), whether it is
        the card Stern released (PAD-426) and the project's revision history
        from its fingerprint (PAD-427).  PAD-1585: the one-click port's and
        an update's extracts record the same, so the new project knows its
        card (its modes are checked and carried against it).  *status* (text)
        says which check is running (the footer, PLAN-progress-bar.md PR 2)."""
        status = status or (lambda text: None)
        status("Checking the card: its version...")
        try:
            ver, exact = mfr.card_version(in_path)
            if ver and exact:
                from .core.extract_source import (
                    amend_extract_source)
                amend_extract_source(out_path, card_version=ver)
        except Exception:
            pass
        # Was this the card Stern released?  The project keeps
        # the answer, so its baseline is known to be stock or
        # known to be someone's build (PAD-426).  Every file's
        # bytes are hashed: a card built elsewhere can keep
        # Stern's records for files it replaced.
        status("Checking the card: is it the card the maker released...")
        try:
            check = getattr(mfr, "stock_check", None)
            stock = check(in_path, deep=True) if check else None
            if stock and stock["status"] in ("official",
                                             "modified"):
                from .core.extract_source import (
                    amend_extract_source)
                amend_extract_source(out_path, stock={
                    k: stock[k] for k in ("status", "label",
                                          "sidx", "text")})
                say(
                    "Source card: " + stock["text"],
                    "success" if stock["status"] == "official"
                    else "warning")
        except Exception:
            stock = None
        # The project's revision history starts (or carries on)
        # from this card's fingerprint (PAD-427).
        status("Checking the card: its fingerprint...")
        try:
            from .core import lineage
            info = lineage.card_print(in_path, measure=True)
            if info:
                lineage.note_extract(
                    out_path, os.path.basename(in_path), info,
                    (stock or {}).get("status") or "")
        except Exception:
            pass
        # Simon (DragonRR), 2026-11-28: "we need to cover all cards" - a hash of the whole
        # card file, so the Select card tab's "Existing extraction" box can tell this
        # card from another of the same name and size, for every maker (core/card_hash.py).
        try:
            from .core import card_hash
            from .core.extract_source import amend_extract_source
            shown = [-1]

            def _hash_prog(done, total):
                pct = int(100 * done / total) if total else 0
                if pct != shown[0]:
                    shown[0] = pct
                    status("Checking the card: reading it all for its hash %d%%" % pct)
            digest = card_hash.card_sha256(in_path, progress=_hash_prog)
            if digest:
                amend_extract_source(out_path, card_sha256=digest)
        except Exception:
            pass

    def _port_sub_runner(self):
        """``(log_cb, progress_cb, extract, run_sub)`` for a port worker:
        *extract(raw, ws)* runs the plugin's full extract as ``self.pipeline``
        (so Stop cancels it) and raises when it fails; *run_sub* runs any
        sub-pipeline the same way."""
        log_cb = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        progress_cb = (lambda c, t, d="":
                       self.msg_queue.put(ProgressMsg(c, t, d)))
        box = {}

        def step_done(success, summary):
            box["ok"], box["summary"] = success, summary

        def run_sub(pipeline):
            self.pipeline = pipeline
            box.clear()
            pipeline.run()
            if not box.get("ok"):
                raise RuntimeError(box.get("summary") or "step failed")
            return box.get("summary")

        def extract(raw, ws):
            os.makedirs(ws, exist_ok=True)
            p = self._current_mfr.make_extract_pipeline(
                raw, ws, log_cb, lambda i: None, progress_cb, step_done)
            if hasattr(p, "set_log_line_cb"):
                p.set_log_line_cb(self._post_log_line)
            run_sub(p)
            # PAD-1585: the new extract knows its card, as an Extract does
            write_extract_source(ws, raw)
            self._record_extract_facts(raw, ws, self._current_mfr, log_cb)

        run_sub.step_done = step_done
        return log_cb, progress_cb, extract, run_sub

    def _report_news(self, project, job, log_cb, progress_cb=None):
        """Compare *job*'s new extract with *project*, log it, write the full
        list beside the builds and show it on the Mod Pack tab.  Never
        raises: the port goes on without it."""
        from .core import version_file, version_news
        layout = self._version_layout(project)
        try:
            log_cb("Comparing %s with this project's version..."
                   % os.path.basename(job["raw"]), "info")
            new = {"version": ""}
            old = ""
            if layout is not None:
                new = version_file.identify(self._current_mfr, job["raw"], job["workspace"])
                src = (read_extract_source(project) or {}).get("input_path") or ""
                old = version_file.identify(self._current_mfr, src, project)["version"]
            news = version_news.compare(project, job["workspace"], layout=layout,
                                        old_version=old, new_version=new["version"])
            if not news.get("new_version") and hasattr(self._current_mfr,
                                                       "card_version"):
                try:   # an extract with no record of its card: ask the card
                    news["new_version"] = self._current_mfr.card_version(
                        job["raw"])[0] or ""
                except Exception:                   # noqa: BLE001
                    pass
            for level, line in version_news.summary_lines(news):
                log_cb(line, level)
            page = version_news.for_page(news)
            stem = os.path.splitext(os.path.basename(job["raw"]))[0]
            report = os.path.join(os.path.dirname(job["workspace"]),
                                  stem + version_news.REPORT_SUFFIX)
            try:
                version_news.write_report(news, report)
                log_cb("The full list: %s" % report, "info")
                page["report"] = report
            except OSError as e:
                log_cb("Couldn't write the list (%s)." % e, "warning")
            page["card"] = os.path.basename(job["raw"])
            modes = getattr(self._current_mfr, "mode_news", None)
            if layout is not None:
                from .core import version_modes
                got = version_modes.plan(self._current_mfr, project, job["workspace"], job["raw"], new["version"])
                page["modes"] = " ".join(t[7:] if t.startswith("Modes: ") else t for _lv, t in got["lines"])
                if page["modes"]:
                    log_cb("Modes: " + page["modes"], "info")
            elif modes is not None:
                try:
                    page["modes"] = modes(
                        job["raw"], project,
                        progress=(lambda f, s="": progress_cb(
                            int(f * 100), 100, s or "Modes"))
                        if progress_cb else None,
                        cancel=lambda: self._cancel_requested) or ""
                except Exception as e:              # noqa: BLE001
                    page["modes"] = ""
                    log_cb("Couldn't check modes on this card: %s" % e,
                           "warning")
                if page["modes"]:
                    log_cb("Modes: " + page["modes"], "info")
            show = getattr(self.window, "_show_news", None)
            if show is not None:
                self.msg_queue.put(UiCallMsg(lambda: show(page)))
            return news
        except Exception as e:                      # noqa: BLE001
            log.exception("what's new failed")
            log_cb("Couldn't compare the versions: %s" % e, "warning")
            return None

    def _run_whats_new(self, project, jobs):
        """Worker body of :meth:`_start_whats_new`."""
        from .core import mod_port, version_news
        log_cb, progress_cb, extract, _run_sub = self._port_sub_runner()
        heads = []
        clear = getattr(self.window, "_show_news", None)
        if clear is not None:
            self.msg_queue.put(UiCallMsg(lambda: clear(None)))
        for i, job in enumerate(jobs):
            if self._cancel_requested:
                break
            name = os.path.basename(job["raw"])
            log_cb("=== What's new %d of %d: %s ===" % (i + 1, len(jobs), name),
                   "info")
            try:
                if mod_port.has_baseline(job["workspace"]):
                    log_cb("Reusing the finished extract at %s."
                           % job["workspace"], "info")
                else:
                    log_cb("Extracting %s first (once: Port + build reuses "
                           "it)." % name, "info")
                    extract(job["raw"], job["workspace"])
            except Exception as e:                  # noqa: BLE001
                if self._cancel_requested:
                    break
                heads.append("%s: couldn't extract it - %s" % (name, e))
                continue
            news = self._report_news(project, job, log_cb, progress_cb)
            heads.append("%s: %s" % (name, version_news.headline(news))
                         if news else "%s: couldn't compare" % name)
        ok = len(heads) == len(jobs) and not any(
            "couldn't" in h for h in heads)
        self.msg_queue.put(DoneMsg(ok, "\n".join(heads) or "Canceled"))

    def _run_port_chain(self, project, jobs, gate=None, after=None, quiet=None):
        """Worker-thread body of the one-click port: bind the app's extract /
        transfer / stage / write services and hand the sequencing to
        :func:`core.mod_port.run_ports`.  Every sub-pipeline is installed as
        ``self.pipeline`` while it runs, so the ordinary Stop button cancels
        the live step and the chain stops at the next boundary.

        PAD-1585: *gate(ws, plan)* runs after the transfer is planned and
        before anything is applied or built (an update's "what can't be
        carried" question; it raises PortSkip to stop) and may return
        *post(ws)*, run after the transfer is applied (the update's modes)
        and returning words for the summary; *after(results)* runs on the UI
        thread once the chain is done.  PAD-2553: *quiet* keeps what else the
        owner should know of the build."""
        from .core import mod_port, mod_transfer, transfer_groups

        _show_trip(self, {"route": "port", "stage": "clear"}, from_worker=True)
        log_cb, progress_cb, extract, run_sub = self._port_sub_runner()
        step_done = run_sub.step_done
        phase_cb = lambda i: None
        by_ws = {job["workspace"]: job for job in jobs}

        def transfer(ws):
            # What the new version adds, before the mods go onto it (PAD-1388)
            # PAD-1585: an update's jobs each name their own project (every
            # image of a multi-boot card's game)
            src = (by_ws.get(ws) or {}).get("project") or project
            if ws in by_ws:
                self._report_news(src, by_ws[ws], log_cb, progress_cb)
            layout, own = self._version_layout(src), None
            if layout is None:
                plan = mod_transfer.plan_transfer(src, ws, log_cb=log_cb)
            else:
                from .core import version_file, version_modes
                raw = (by_ws.get(ws) or {}).get("raw") or ""
                plan = mod_transfer.plan_transfer(src, ws, log_cb=log_cb, layout=layout)
                own = version_modes.plan(self._current_mfr, src, ws, raw,
                                         version_file.identify(self._current_mfr, raw, ws)["version"])
            for level, line in mod_transfer.plan_detail_lines(plan) + (own["lines"] if own else []):
                log_cb(line, level)
            tid, drawn = transfer_groups.new_id(), {}
            job = by_ws.get(ws) or {}
            ends = (_trip_side(src), _trip_side(ws, os.path.basename(job.get("raw") or "")))

            def draw(stage, res=None, modes=None):
                drawn["stage"] = stage
                _show_trip(self, transfer_groups.trip(tid, "port", stage, *ends, plan, res, target=ws, modes=modes),
                           from_worker=True)
            draw("ready", modes=transfer_groups.modes_of(own))
            try:
                return carry_over(ws, src, layout, own, plan, draw)
            except BaseException:
                if drawn["stage"] != "done":            # stopped or failed: nothing went over
                    _show_trip(self, {"id": tid, "stage": "gone"}, from_worker=True)
                raise

        def carry_over(ws, src, layout, own, plan, draw):
            totals = plan["totals"]
            post = None
            if gate is not None:
                post = gate(ws, plan) if own is None else gate(ws, plan, own)
            modes = transfer_groups.modes_of(own) if own is not None else getattr(post, "modes", None)
            if modes:
                draw("ready", modes=modes)
            if own is not None:
                if totals["transfer"] == 0 and own["state"] not in ("carry", "same"):
                    draw("done", modes=modes)
                    raise mod_port.PortSkip("none of the project's changes have a place in the new version")
            elif totals["transfer"] == 0:
                draw("done", modes=getattr(post, "not_built", None))
                raise mod_port.PortSkip(
                    "none of the project's mods have a matching slot or "
                    "text on this card")
            if totals["flagged"]:
                log_cb("%d audio slot(s) whose index now holds a DIFFERENT "
                       "sound were skipped (the safe default; assign those "
                       "by hand on the Replace tab if you want them)."
                       % totals["flagged"], "warning")
            if own is None:
                res = mod_transfer.apply_transfer(src, ws, plan, include_flagged=False)
            else:
                from .core import version_modes
                res = mod_transfer.apply_transfer(src, ws, plan, include_flagged=False, layout=layout)
                got = version_modes.carry(own)
                modes = transfer_groups.modes_of(own, got["moved"])
                if own["state"] == "carry":
                    for level, line in got["lines"]:
                        log_cb(line, level)
                    n = len(got["moved"])
                    post = lambda _ws: "%d custom mode%s carried" % (n, "" if n == 1 else "s")  # noqa: E731
            for level, line in res.get("carry_lines") or ():
                log_cb(line, level)
            more = post(ws) if callable(post) else ""
            draw("done", res, modes=modes if own is not None else getattr(post, "modes", None))
            return ("%d audio, %d video, %d image, %d text transferred%s%s%s%s"
                    % (res["audio"], res["video"], res["image"],
                       res["text"], mod_transfer.carried_words(res),
                       ("; %d slot(s) with random clips"
                        % res["video_variants"])
                       if res.get("video_variants") else "",
                       ("; %d sound(s) with music mode files"
                        % res["sound_modes"])
                       if res.get("sound_modes") else "",
                       ("; " + more) if more else ""))

        def stage(ws):
            pend_a = self._stage_pending_audio(ws)
            pend_v = self._stage_pending_video(
                ws, cancel_cb=lambda: self._cancel_requested)
            pend_i = self._stage_pending_image(ws)
            pending = pend_a[0] + pend_v[0] + pend_i[0]
            staged = pend_a[1] + pend_v[1] + pend_i[1]
            failures = pend_a[2] + pend_v[2] + pend_i[2]
            if pending and not staged:
                raise RuntimeError(
                    "none of the %d transferred replacement(s) could be "
                    "applied, so this build would be an unmodified copy.\n%s"
                    % (pending, self._failure_lines(failures)))
            if failures:
                log_cb("%d transferred replacement(s) could not be applied "
                       "on this target — the build carries the rest (see "
                       "above)." % len(failures), "warning")
                if quiet is not None:
                    quiet.more(ws, ["%s could not be applied: %s" % (rel, err) for rel, err in failures])

        def write(raw, ws, out):
            err = build_output.ensure_dir_for(out)
            if err:
                raise RuntimeError(err)
            # PAD-2174: DoomWalrus666's 16 GB project ported onto Stern's 8 GB
            # card of the new code was refused for room.  A card the project
            # doesn't fit at its own size is built again for the smallest SD
            # card size that holds it (card_size.port_grow), for this card
            # alone; the replacements the first try converted are reused.
            tried = []
            try:
                while True:
                    pipe = self._current_mfr.make_write_pipeline(
                        raw, ws, out, log_cb, phase_cb, progress_cb, App._noting_project(self, step_done, ws, out))
                    try:
                        run_sub(pipe)
                        break
                    except RuntimeError:
                        refusal = getattr(pipe, "card_size_refusal", None)
                        if refusal is None or self._cancel_requested:
                            raise
                        from .plugins.stern import card_size as cs
                        grow = cs.port_grow(refusal, tried)
                        if not grow:
                            raise
                        tried.append(grow)
                        log_cb("The project doesn't fit on %s at its own size, "
                               "so it is built again for %s SD card, the "
                               "smallest that holds it. The machine needs an "
                               "SD card of %s or bigger for it."
                               % (os.path.basename(raw), cs.a_words(grow),
                                  cs.words(grow)), "warning")
                        if quiet is not None:
                            quiet.more(ws, ["It needs an SD card of %s or bigger, more than the maker's own."
                                            % cs.words(grow)])
                        os.environ[self._CARD_SIZE_ENV] = grow
            finally:
                os.environ.pop(self._CARD_SIZE_ENV, None)
            if tried:
                from .plugins.stern import card_size as cs
                return ("built for %s SD card, so the machine needs one "
                        "that big" % cs.a_words(tried[-1]))
            return None

        # The SD card size on the Write tab (PAD_STERN_CARD_SIZE, process-wide)
        # is the size of the SD card in THIS project's machine.  The cards a
        # port builds are other games' cards, and the port's confirmation
        # never mentions a size, so each one builds at its own original's
        # size; the Write tab's choice is back in force when the chain ends.
        # PAD_STERN_CARD_SIZE_FIXED tells a ported card that runs out of room
        # to build that card on its own for a bigger size, never to set a
        # size this chain ignores.  PAD-2174: write() builds such a card
        # again for the smallest size that holds it before it gives up.
        fixed_env = "PAD_STERN_CARD_SIZE_FIXED"     # card_size.FIXED_ENV
        asked = os.environ.pop(self._CARD_SIZE_ENV, None)
        os.environ[fixed_env] = "1"
        if asked and self._version_layout(project) is None:
            log_cb("Each ported card is built at its own original's size, "
                   "or bigger when the project doesn't fit there: the SD "
                   "card size on the Write tab (%s) is for this project's "
                   "own card." % (
                       "smaller 16 GB" if asked == "16S"    # card_size.SMALL
                       else asked.replace("G", " GB")), "info")
        try:
            results = mod_port.run_ports(
                jobs, extract, transfer, stage, write, log_cb,
                lambda: self._cancel_requested)
        finally:
            os.environ.pop(fixed_env, None)
            self._apply_card_size_env(self._card_size_setting())
        ok = bool(results) and all(s == "ok" for _j, s, _d in results)
        self.msg_queue.put(DoneMsg(ok, mod_port.summarize(
            results, "card image" if self._version_layout(project) is None else "update")))
        if after is not None:
            self.msg_queue.put(UiCallMsg(lambda: after(results)))

    def _run_pipeline_with_audio(self, assets_dir, original=None):
        """Worker-thread entry for a Write run: apply any Replace-Audio,
        Replace-Video and Replace-Image assignments into the assets folder
        first, then run the pipeline (which repacks the now-changed files).

        Guards against a *silent no-op build*: if the user assigned
        replacements but NONE could be staged (e.g. ffmpeg missing, so every
        convert failed), building would copy the original image unchanged and
        report success — the user flashes it and sees none of their edits.
        We stop loudly instead.  Partial failures are remembered so the
        success dialog can flag which replacements were skipped.

        With *original*, the plugin's ``write_preflight`` runs first: a build
        that could never finish (Stern: an SD card size this original or this
        computer can't build) is refused before anything is staged.  For the
        SD card size that is the backstop: the Write tab asks the computer
        off the UI loop as soon as a bigger size is chosen, and the Build /
        flash dialog refuses on that answer before its Erase confirmation
        (WriteTab.card_size_problem); this catches a build started before the
        answer was in.  It also gets the project folder, the build's output
        and the prerequisite strip's finished answers (Stern: assigned videos
        that can't fit the card even before they are converted are refused
        here, not after an hour of converting them).

        DragonRR (2026-12-07, PLAN-progress-bar.md PR 3): a pipeline with a
        progress plan (``begin_plan``) has it started here, so the checks and
        the conversions - "the hour the staging's re-encodes can take" - are
        steps under the bar with their own counts, not "Starting..."."""
        plan = (self.pipeline.begin_plan()
                if hasattr(self.pipeline, "begin_plan") else None)

        def _plan_step(key):
            if plan is not None:
                try:
                    plan.step(key)
                except Exception:                       # noqa: BLE001
                    pass

        def _plan_count(c, t, d=""):
            if plan is not None:
                plan.progress(c, t, d)

        def _plan_off():
            if plan is not None:
                plan.close()
        _plan_step("preflight")
        if original:
            why = None
            try:
                mfr = self._current_mfr
                from .core.registry import Manufacturer
                if isinstance(mfr, Manufacturer):
                    try:
                        rows = self.ctx.store.get("shell", "prereqs") or []
                    except Exception:                   # noqa: BLE001
                        rows = []
                    why = mfr.write_preflight(
                        original, assets_dir=assets_dir,
                        output_path=getattr(self.pipeline, "output_path",
                                            None),
                        update=getattr(self.pipeline, "update", None),
                        prereqs={r["name"]: r["state"] == "ok" for r in rows
                                 if r.get("state") in ("ok", "missing")})
                else:
                    why = mfr.write_preflight(original)
            except Exception:                           # noqa: BLE001
                why = None      # the pipeline's own checks still run
            if why:
                self._staging_failures = []
                # a room refusal carries its WontFit: _on_done offers the SD
                # card size that fits (_offer_bigger_card)
                self._space_refusal = getattr(why, "refusal", None)
                self.msg_queue.put(LogMsg(
                    "Not building: %s" % why, "error"))
                _plan_off()
                self.msg_queue.put(DoneMsg(False, why))
                return
        counted = {"progress_cb": _plan_count} if plan is not None else {}
        try:
            _plan_step("stage_audio")
            pend_a = self._stage_pending_audio(assets_dir, **counted)
            _plan_step("stage_video")
            pend_v = self._stage_pending_video(
                assets_dir, cancel_cb=lambda: self._cancel_requested,
                **counted)
            _plan_step("stage_images")
            pend_i = self._stage_pending_image(assets_dir, **counted)
        except BaseException:
            # PR #76 review: a conversion that raises stops the plan too, or
            # its watchdog would creep the bar on with nothing running
            _plan_off()
            raise
        pending = pend_a[0] + pend_v[0] + pend_i[0]
        staged = pend_a[1] + pend_v[1] + pend_i[1]
        failures = pend_a[2] + pend_v[2] + pend_i[2]
        self._staging_failures = failures

        if self._cancel_requested:
            # The user cancelled during staging — don't dress the partial
            # staging up as a failure, and don't start the pipeline just to
            # have it notice the cancel.  _on_done shows the Cancelled state.
            _plan_off()
            self.msg_queue.put(DoneMsg(False, "Canceled."))
            return

        if pending and not staged:
            msg = (
                f"None of your {pending} assigned replacement(s) could be "
                f"applied, so the update was NOT built — the output would have "
                f"been an unmodified copy of the original image (it boots fine "
                f"but shows none of your changes).\n\n"
                f"{self._failure_lines(failures)}\n\n"
                f"{self._noop_stage_hint()}")
            self.msg_queue.put(LogMsg(
                "Aborting build: none of the assigned replacements could be "
                "applied, so the output would be unmodified.", "error"))
            _plan_off()
            self.msg_queue.put(DoneMsg(False, msg))
            return

        self.pipeline.run()

    def _sidecar_pending(self, assets_dir, kind):
        """Rebuild a ``pending_<kind>_assignments``-shaped tuple straight from
        *assets_dir*'s ``.staged_changes.json``.

        The Replace tabs restore the sidecar into memory only when they scan
        the folder — if none has this session (mods just transferred in, or
        the app reopened straight onto Write), ``pending_*_assignments``
        returns None and the build would silently drop the recorded
        assignments.  This fallback re-derives the tuple on the write worker
        thread: re-scan the slots, filter the sidecar to live entries
        (``staged_changes.live_assignments``), probe just the assigned video
        slots, and read the toggles from the sidecar (GUI defaults when the
        sidecar predates them).  Returns ``None`` when the sidecar has nothing
        live for this folder."""
        from .core import staged_changes

        mfr = self._current_mfr
        cap = {"audio": "replace_audio", "video": "replace_video",
               "image": "replace_image"}[kind]
        if (mfr is None or not getattr(mfr.capabilities, cap, False)
                or not assets_dir or not os.path.isdir(assets_dir)):
            return None
        saved = staged_changes.load(assets_dir)
        # the game's own clips unlocked for color on the Video tab (PAD-336)
        from .core import colour_profile
        stock = (colour_profile.stock_video_rels(saved)
                 if kind == "video" else [])
        if not saved.get(kind) and not stock:
            return None

        def _hook(name):
            try:
                return getattr(mfr, name)(assets_dir)
            except Exception:
                return None

        if kind == "audio":
            from .core.audio_slots import scan_audio_slots
            slots = scan_audio_slots(assets_dir,
                                     roots=_hook("audio_slot_dirs"),
                                     keep_dirs=_hook("slot_keep_dirs") or (),
                                     exts=_hook("audio_slot_exts"))
        elif kind == "video":
            from .core.video_slots import scan_video_slots
            slots = scan_video_slots(assets_dir,
                                     roots=_hook("video_slot_dirs"),
                                     keep_dirs=_hook("slot_keep_dirs") or (),
                                     exts=_hook("video_slot_exts"),
                                     probe=False)
        else:
            from .core.image_slots import scan_image_slots
            slots = scan_image_slots(assets_dir,
                                     roots=_hook("image_slot_dirs"),
                                     keep_dirs=_hook("slot_keep_dirs") or (),
                                     exts=_hook("image_slot_exts"),
                                     probe=False)
        slots_by_rel = {s.rel_path: s for s in slots}
        assignments = staged_changes.live_assignments(saved.get(kind),
                                                      slots_by_rel)
        # Never silently drop a recorded replacement: a disconnected NAS or a
        # re-extract that renamed slots looks identical to "nothing assigned",
        # and the result is a build/export missing the user's changes with no
        # trace in the log (a tester).
        dropped = staged_changes.dropped_assignments(saved.get(kind),
                                                     slots_by_rel)
        if dropped:
            for rel, path, why in dropped[:6]:
                self.msg_queue.put(LogMsg(
                    f"Recorded {kind} replacement for \"{rel}\" can't be "
                    f"applied — {why}:\n        {path}", "error"))
            if len(dropped) > 6:
                self.msg_queue.put(LogMsg(
                    f"…and {len(dropped) - 6} more recorded {kind} "
                    f"replacement(s) like this.", "error"))
            if not assignments:
                self.msg_queue.put(LogMsg(
                    f"NONE of the {len(dropped)} recorded {kind} "
                    f"replacement(s) for this folder can be applied — "
                    f"continuing WITHOUT them. If they live on a NAS or "
                    f"mapped drive, reconnect it and retry; otherwise "
                    f"re-assign them on the Replace tab.", "error"))
            # A build is exactly where a moved project bites: this is the
            # run that quietly comes out unmodified.  Name the one-pass cure
            # (PAD-131) rather than leaving "re-assign them" as the only
            # advice on a folder with hundreds of them.
            self.msg_queue.put(LogMsg(
                'If this project or your replacement files moved to another '
                'PC or drive, Project ▾ → "Relink moved files…" re-points '
                'them all from one folder you pick.', "info"))
        if not assignments and not any(r in slots_by_rel for r in stock):
            return None

        if kind == "audio":
            keep_map = saved.get("audio_keep") or {}
            keep_full = frozenset(r for r in assignments if keep_map.get(r))
            trim = bool(saved.get("audio_trim",
                                  self.window.audio_trim_var.get()))
            return (slots_by_rel, assignments, trim, keep_full)
        if kind == "video":
            # Probe only the assigned slots — the tab's background pass probes
            # the whole folder, far too slow to repeat here per build.
            # Each probe is an ffprobe process, so they run several at once:
            # one after another, a retheme's 300 clips took 13 s before the
            # first clip was staged (PAD-599).
            from concurrent.futures import ThreadPoolExecutor
            from .core.video import backend_for, detect_video_info

            def _probe(s):
                try:
                    s.info = detect_video_info(s.abs_path)
                except Exception:
                    s.info = None
                s.probed = True

            todo = [slots_by_rel[rel] for rel in assignments
                    if slots_by_rel[rel].info is None
                    and backend_for(slots_by_rel[rel].abs_path) is None]
            if todo:
                with ThreadPoolExecutor(max_workers=min(8, len(todo))) as ex:
                    list(ex.map(_probe, todo))
            return (slots_by_rel, assignments,
                    bool(saved.get("video_trim",
                                   self.window.video_trim_var.get())),
                    bool(saved.get("video_no_conversion",
                                   self.window.video_no_conversion_var.get())),
                    {rel: bool(v) for rel, v
                     in (saved.get("video_asis_slots") or {}).items()
                     if rel in assignments},
                    {rel: v for rel, v
                     in (saved.get("video_length_slots") or {}).items()
                     if rel in assignments},
                    frozenset(r for r in (saved.get("video_sharpen") or ())
                              if r in assignments))
        return (slots_by_rel, assignments,
                frozenset(r for r in (saved.get("image_keep_size") or ())
                          if r in assignments),
                frozenset(r for r in (saved.get("image_sharpen") or ())
                          if r in assignments))

    # ------------------------------------------------------------------
    # PAD-2278: picks are converted before the build asks for them
    # ------------------------------------------------------------------
    def _early_start(self):
        """The worker that does it (webui/early_convert.py), and what tells
        it to look."""
        from .core import staged_changes
        from .webui.early_convert import EarlyConverter
        self._early = EarlyConverter(self.root, self._early_job,
                                     self.window.emulator_up)
        staged_changes.watch(self._early.poke)

    def _early_stop(self):
        early = getattr(self, "_early", None)
        if early is not None:
            from .core import staged_changes
            staged_changes.unwatch(early.poke)
            early.close()

    def _early_poke(self):
        early = getattr(self, "_early", None)
        if early is not None:
            early.poke()

    # -- PAD-2343: the project's earlier states -------------------------------
    def _keeper_start(self):
        """Keep how the open project was, a while after each change (Project > Change history)."""
        if self._capture_run() and not os.environ.get("PAD_TIME_KEEPER"):
            return
        from .core import history_log, staged_changes
        from .webui.time_keeper import TimeKeeper, modes_maker

        def look():
            folder = self._project_folder()
            if not folder or not os.path.isdir(folder):
                return None
            return (folder,) + tuple(modes_maker(self.window))

        self._keeper = TimeKeeper(self.root, look, lambda text, level="info": self.msg_queue.put(LogMsg(text, level)))
        staged_changes.watch(self._keeper.poke)
        history_log.WATCHERS.append(self._keeper.poke)
        self._keeper.start()

    def _keeper_stop(self):
        keeper, self._keeper = getattr(self, "_keeper", None), None
        if keeper is None:
            return
        from .core import history_log, staged_changes
        staged_changes.unwatch(keeper.poke)
        if keeper.poke in history_log.WATCHERS:
            history_log.WATCHERS.remove(keeper.poke)
        keeper.close()

    def _keep_first(self, folder):
        """Before something replaces a lot of the project in *folder*: keep how it is now.  False when the user
        pressed Cancel meanwhile, or something else started: the caller stops there."""
        self._kept_point = None
        if getattr(self, "_keeper", None) is None or not folder:
            return True
        svc = self.window.service("shellx")
        if svc is None or not svc.tm_first(folder):
            return svc is None
        self._kept_point = (folder, svc._tm_point) if svc._tm_point else None
        return not self.window._is_running()

    def _undo_words(self, folder):
        """The last line of a question that throws changes away: whether they can come back."""
        svc = self.window.service("shellx") if getattr(self, "_keeper", None) is not None else None
        if svc is not None and svc._tm_on(folder):
            return "You can take it back in Project > Change history."
        return "It can't be undone."

    def _recover_project(self, folder):
        """A going back that was cut off (a crash, the power) left *folder* half changed: put it as it was before.
        Returns the project's anchor when that changed something, else None."""
        from .core import project_file, time_machine
        try:
            if not folder or not time_machine.unfinished(folder):
                return None
            if time_machine.recover(folder):
                self.msg_queue.put(LogMsg("Going back to an earlier state was cut off, so PAD put the project as it "
                                          "was before.", "warning"))
            else:
                self.msg_queue.put(LogMsg("Going back to an earlier state was cut off, and some files are in use by "
                                          "another program. Close it and open the project again.", "error"))
            return project_file.load_anchor(folder)
        except (OSError, ValueError):
            return None

    def _on_running_change(self, running):
        self._early_running(running)
        keeper = getattr(self, "_keeper", None)
        if keeper is not None:
            keeper.set_running(running)
        self.jobs.running(running)
        if running:
            from .core import not_written, wsl_rescue
            wsl_rescue.new_run()
            not_written.forget()

    def _early_running(self, running):
        early = getattr(self, "_early", None)
        if early is not None:
            early.set_running(running)

    def _early_paused(self):
        """Held around whatever writes the project's own files."""
        import contextlib
        early = getattr(self, "_early", None)
        return contextlib.nullcontext() if early is None else early.pause()

    def _early_job(self):
        """The open project's picks, for the worker; on the window's loop.
        A kind whose tab has not listed this folder yet is left out."""
        from .core import staged_changes
        from .webui.early_convert import Job
        folder = (self.window.write_assets_var.get() or "").strip()
        if not folder or not os.path.isdir(folder) or not self._current_mfr:
            return None
        saved = staged_changes.load(folder) or {}
        options = [v for k, v in sorted(saved.items())
                   if k not in ("audio", "video", "image")]
        options.append(self._audio_level_rule())
        stagings, facts = {}, {}
        for kind, pending, staging in (
                ("audio", self.window.pending_audio_assignments,
                 self._audio_staging),
                ("video", self.window.pending_video_assignments,
                 self._video_staging),
                ("image", self.window.pending_image_assignments,
                 self._image_staging)):
            pend = pending(folder)
            if pend:
                stagings[kind] = (lambda s=staging, p=pend: s(folder, pend=p))
                facts[kind] = list(pend[1:]) + options
            elif not saved.get(kind):
                stagings[kind] = None
        return Job(folder, stagings, facts, self._colour_on_display())

    def _use_converted_ahead(self, kind, assets_dir, staging, cancel_cb=None):
        """Put what was converted ahead over its slots, just before the
        staging that would convert it (and that then keeps it)."""
        from .core import colour_profile, convert_ahead
        n = convert_ahead.adopt(kind, assets_dir, staging,
                                colour_profile.active(assets_dir),
                                cancel_cb=cancel_cb)
        if n:
            self.msg_queue.put(LogMsg(
                f"{n} of them {'was' if n == 1 else 'were'} already "
                f"converted while you worked.", "info"))

    def _stage_pending_audio(self, assets_dir, progress_cb=None):
        """Convert + write the user's assigned replacement tracks over the
        matching files in *assets_dir* (so the Write pipeline that follows
        repacks them).  Runs on the write worker thread; logs via the queue.

        Returns ``(pending, staged, failures)`` — *pending* is how many
        replacements were assigned for this folder, *staged* how many landed on
        disk, *failures* a list of ``(label, error)``.  ``(0, 0, [])`` when
        nothing is assigned for this folder."""
        staging = self._audio_staging(assets_dir)
        if not staging:
            return (0, 0, [])
        assignments = staging["assignments"]
        from .core.audio_slots import stage_replacements
        log_cb = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        self.msg_queue.put(LogMsg(
            f"Applying {len(assignments)} audio replacement(s) to the "
            f"assets folder...", "info"))
        try:
            with self._early_paused():
                self._use_converted_ahead("audio", assets_dir, staging)
                staged, failures = stage_replacements(
                    log_cb=log_cb, assets_dir=assets_dir,
                    progress_cb=progress_cb, **staging)
            self.msg_queue.put(LogMsg(
                f"Applied {staged} audio replacement(s)."
                + (f"  {len(failures)} could not be converted (see above)."
                   if failures else ""),
                "success" if not failures else "error"))
            from .core import history_log
            history_log.record(assets_dir,
                               "audio  applied %d of %d replacement(s) to "
                               "the project folder (build)"
                               % (staged, len(assignments)))
            return (len(assignments), staged,
                    [(f"audio: {rel}", err) for rel, err in failures])
        except Exception as e:
            self.msg_queue.put(LogMsg(
                f"Audio replacement failed: {e}", "error"))
            return (len(assignments), 0, [("audio replacements", str(e))])

    def _audio_staging(self, assets_dir, pend=None):
        """:meth:`_video_staging` for the sounds, or ``None``.  *pend*: the
        tab's own answer when the caller has it (PAD-2278)."""
        if pend is None:
            pend = (self.window.pending_audio_assignments(assets_dir)
                    or self._sidecar_pending(assets_dir, "audio"))
        if not pend:
            return None
        slots_by_rel, assignments, trim, keep_full = pend
        if trim and self.window._audio_grow_active(assets_dir):
            # A longer replacement is the engine's to place: it grows the
            # sound bank, or, when this write can't, fits the clip to its slot
            # itself (and pads a shorter one).  Trimming it here first threw
            # away the very part the growth was for, so a whole song assigned
            # to a 38 s music loop still went on the card at 38 s with the
            # option ticked (PAD-174).
            trim = False
        # PAD-1774: each sound's EQ, as the Replace Audio tab saved it
        from .core import staged_changes as _sc
        sidecar = _sc.load(assets_dir) or {}
        eqs = sidecar.get("audio_eq") or {}
        levels, rule = None, None
        mfr = getattr(self, "_current_mfr", None)
        if mfr is not None and getattr(mfr.capabilities,
                                       "audio_level_at_staging", False):
            # PAD-2124: these makers' games play the staged file as it
            # is, so it is leveled here, as a Stern encoder levels it
            from .plugins.stern import audio_profiles as _APr
            levels, eqs = _APr.shown_set(sidecar)
            rule = self._audio_level_rule()
        return dict(slots_by_rel=slots_by_rel, assignments=assignments,
                    trim_to_length=trim, keep_full_rels=keep_full,
                    eq_by_rel=eqs, level_by_rel=levels, level_rule=rule)

    def _audio_level_rule(self):
        """PAD-2124: how staging levels replacements, from the Advanced Audio
        Options' Replacement loudness row: ``{"how", "project"}``, "how" the
        match to the stock sound (the default), full scale or the file's own
        level."""
        from .core import audio_balance as AB
        d = dict(self._AUDIO_ADV_DEFAULTS)
        d.update(self._settings.get("audio_advanced") or {})
        try:
            ldb = int(d.get("loudness_db") or 0)
        except (TypeError, ValueError):
            ldb = 0
        return {"how": AB.level_how(d),
                "project": max(min(ldb, AB.OFFSET_MAX), -AB.OFFSET_MAX)}

    def _stage_pending_video(self, assets_dir, cancel_cb=None,
                             progress_cb=None, staging=None):
        """Re-encode + write the user's assigned replacement clips over the
        matching files in *assets_dir* (so the Write pipeline that follows
        repacks them).  Runs on the write worker thread; logs via the queue.
        Returns ``(pending, staged, failures)`` — see _stage_pending_audio.

        *cancel_cb* is polled between clips AND inside each re-encode (long
        clips can take many minutes), so the Write flow's Cancel button works
        during staging.  *progress_cb* is stage_replacements' own.
        *staging* is :meth:`_video_staging`'s answer when the caller already
        has it."""
        if staging is None:
            staging = self._video_staging(assets_dir)
        if not staging:
            return (0, 0, [])
        assignments = staging["assignments"]
        best = staging["best_quality"]
        log_cb = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        self.msg_queue.put(LogMsg(
            f"Applying {len(assignments)} video replacement(s) to the "
            f"assets folder{' at best quality' if best else ''}...", "info"))
        from .core.video_slots import stage_replacements
        options = {k: v for k, v in staging.items()
                   if k not in ("slots_by_rel", "assignments")}
        try:
            with self._early_paused(), self._colour_assets_scope():
                self._use_converted_ahead("video", assets_dir, staging,
                                          cancel_cb)
                staged, failures = stage_replacements(
                    staging["slots_by_rel"], assignments, log_cb=log_cb,
                    cancel_cb=cancel_cb, progress_cb=progress_cb, **options)
            # a clip cut off by Cancel is not one that could not be converted
            bad = [f for f in failures if f[1] != "cancelled"]
            cut = len(bad) < len(failures)
            self.msg_queue.put(LogMsg(
                f"Applied {staged} video replacement(s)."
                + (f"  {len(bad)} could not be converted (see above)."
                   if bad else "")
                + ("  Canceled before the rest." if cut else ""),
                "error" if bad else "warning" if cut else "success"))
            from .core import history_log
            history_log.record(assets_dir,
                               "video  applied %d of %d replacement(s) to "
                               "the project folder (build)"
                               % (staged, len(assignments)))
            return (len(assignments), staged,
                    [(f"video: {rel}", err) for rel, err in failures])
        except Exception as e:
            self.msg_queue.put(LogMsg(
                f"Video replacement failed: {e}", "error"))
            return (len(assignments), 0, [("video replacements", str(e))])

    def _video_staging(self, assets_dir, pend=None):
        """What staging *assets_dir*'s videos is: the keyword arguments of
        :func:`core.video_slots.stage_replacements` (all but its callbacks),
        or ``None`` when there is nothing to stage.  One answer for the
        staging and for the count of it before it starts (PAD-489).
        *pend*: the tab's own answer when the caller has it (PAD-2278)."""
        if pend is None:
            pend = (self.window.pending_video_assignments(assets_dir)
                    or self._sidecar_pending(assets_dir, "video"))
        if not pend:
            return None
        slots_by_rel, assignments, trim, no_conversion, asis = pend[:5]
        lengths = pend[5] if len(pend) > 5 else {}
        sharpen = pend[6] if len(pend) > 6 else frozenset()
        from .core.video_slots import STOCK_SOURCE
        from .core import colour_profile, staged_changes
        # the game's own clips switched on for color (PAD-336): each one is
        # its own replacement, re-encoded with the profile baked in, and
        # only where there is one to bake (Spike 2, a profile that changes
        # something); with No change, put back where an earlier build
        # re-encoded it (PAD-528)
        from .core import staged_originals
        assignments = dict(assignments)
        mfr = self._current_mfr
        try:
            per_file = bool(mfr is not None
                            and mfr.colour_profile_on_display())
        except Exception:                               # noqa: BLE001
            per_file = False
        stock = [rel for rel in (colour_profile.stock_video_rels(
                    staged_changes.load(assets_dir)) if per_file else ())
                 if rel in slots_by_rel and not assignments.get(rel)]
        baked = colour_profile.asset_map(assets_dir, "videos", stock)             if stock else {}
        for rel in stock:
            if rel in baked or staged_originals.has_snapshot(assets_dir, rel):
                assignments[rel] = STOCK_SOURCE
        if not assignments:
            return None
        # "Best quality" is read from the folder's own record, which the
        # Video tab writes the moment it is ticked: the same answer whether
        # the tab has scanned this folder or not.
        best = bool(staged_changes.load(assets_dir).get("video_best_quality"))
        pin_size = False
        if self._current_mfr is not None:
            try:
                pin_size = bool(
                    self._current_mfr.video_pins_byte_size(assets_dir))
            except Exception:
                pin_size = False
        # Simon (2026-11-21): a bigger clip goes on at the most the game
        # shows its slot (plugins/stern/video_sizes.py)
        sizes = {}
        if self._current_mfr is not None:
            try:
                sizes = dict(self._current_mfr.video_sizes(
                    assets_dir, slots_by_rel, assignments) or {})
            except Exception:
                sizes = {}
            # PAD-2421: "as-is" never puts on a clip too big for the machine
            from .core import video_sizes
            big = video_sizes.oversized_asis(
                self._current_mfr, assets_dir, slots_by_rel, assignments,
                asis, no_conversion)
            if big:
                asis = {**(asis or {}), **{rel: False for rel in big}}
        return dict(slots_by_rel=slots_by_rel, assignments=assignments,
                    trim_to_length=trim, no_conversion=no_conversion,
                    assets_dir=assets_dir, pin_byte_size=pin_size,
                    asis_overrides=asis, best_quality=best,
                    length_overrides=lengths,
                    **({"sizes": sizes} if sizes else {}),
                    **({"sharpen": sharpen} if sharpen else {}))

    def _image_staging(self, assets_dir, pend=None):
        """:meth:`_video_staging` for the pictures: ``slots_by_rel``,
        ``assignments`` and ``keep_size``, or ``None``."""
        if pend is None:
            pend = (self.window.pending_image_assignments(assets_dir)
                    or self._sidecar_pending(assets_dir, "image")
                    or self._stock_colour_pending(assets_dir))
        if not pend:
            return None
        # Pictures the user kept at their own size (PAD-154); the Write
        # re-serialises their scene around them.
        return dict(slots_by_rel=pend[0], assignments=pend[1],
                    keep_size=pend[2] if len(pend) > 2 else frozenset(),
                    **({"sharpen": pend[3]}
                       if len(pend) > 3 and pend[3] else {}))

    def _stage_pending_image(self, assets_dir, cancel_cb=None,
                             progress_cb=None, staging=None):
        """Scale + write the user's assigned replacement images over the
        matching files in *assets_dir* (so the Write pipeline that follows
        repacks them).  Runs on the write worker thread; logs via the queue.
        Returns ``(pending, staged, failures)`` — see _stage_pending_audio.
        *cancel_cb*, *progress_cb* and *staging*: as _stage_pending_video's."""
        if staging is None:
            staging = self._image_staging(assets_dir)
        if not staging:
            return (0, 0, [])
        slots_by_rel = staging["slots_by_rel"]
        assignments = staging["assignments"]
        keep_size = staging["keep_size"]
        from .core.image_slots import stage_replacements
        log_cb = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        self.msg_queue.put(LogMsg(
            f"Applying {len(assignments)} image replacement(s) to the "
            f"assets folder...", "info"))
        try:
            with self._early_paused(), self._colour_assets_scope():
                self._use_converted_ahead("image", assets_dir, staging,
                                          cancel_cb)
                staged, failures = stage_replacements(
                    slots_by_rel, assignments, log_cb=log_cb,
                    assets_dir=assets_dir, keep_size=keep_size,
                    progress_cb=progress_cb, cancel_cb=cancel_cb,
                    **({"sharpen": staging["sharpen"]}
                       if staging.get("sharpen") else {}))
            self.msg_queue.put(LogMsg(
                f"Applied {staged} image replacement(s)."
                + (f"  {len(failures)} could not be converted (see above)."
                   if failures else ""),
                "success" if not failures else "error"))
            from .core import history_log
            history_log.record(assets_dir,
                               "image  applied %d of %d replacement(s) to "
                               "the project folder (build)"
                               % (staged, len(assignments)))
            # game pictures corrected behind the unlock (PAD-335) count too
            return (max(len(assignments), staged + len(failures)), staged,
                    [(f"image: {rel}", err) for rel, err in failures])
        except Exception as e:
            self.msg_queue.put(LogMsg(
                f"Image replacement failed: {e}", "error"))
            return (len(assignments), 0, [("image replacements", str(e))])

    def _stock_colour_pending(self, assets_dir):
        """No replacement picked, but game pictures switched on behind the
        Images tab's advanced unlock (PAD-335): the slots to stage them from,
        with no assignment (stage_replacements adds them itself)."""
        from .core import colour_profile
        mfr = self._current_mfr
        if (mfr is None or not getattr(mfr.capabilities, "replace_image",
                                       False)
                or not assets_dir or not os.path.isdir(assets_dir)
                or not (colour_profile.stock_image_rels(assets_dir)
                        or colour_profile.built_image_on(assets_dir))):
            return None
        from .core.image_slots import scan_image_slots
        try:
            roots = mfr.image_slot_dirs(assets_dir)
        except Exception:                               # noqa: BLE001
            roots = None
        try:
            exts = mfr.image_slot_exts(assets_dir)
        except Exception:                               # noqa: BLE001
            exts = None
        try:
            keep = mfr.slot_keep_dirs(assets_dir)
        except Exception:                               # noqa: BLE001
            keep = ()
        slots = scan_image_slots(assets_dir, roots=roots, exts=exts,
                                 probe=False, keep_dirs=keep)
        return ({sl.rel_path: sl for sl in slots}, {}, frozenset())

    def _colour_assets_scope(self):
        """PAD-305: staging corrects the replacement files with the color
        profile only where the Write cannot correct the whole display; on
        Spike 2 the game's shaders carry it (correcting the files too would
        apply it twice), so staging runs with it held off."""
        import contextlib
        from .core import colour_profile
        return (colour_profile.forced(False) if self._colour_on_display()
                else contextlib.nullcontext())

    def _colour_on_display(self):
        """Does the open maker's game correct its display by itself?"""
        mfr = self._current_mfr
        try:
            return bool(mfr is not None and mfr.colour_profile_on_display())
        except Exception:                               # noqa: BLE001
            return False

    def stage_pending_replacements(self, assets_dir, cancel_cb=None,
                                   progress_cb=None, confirm_cb=None,
                                   leave_out=()):
        """Apply every assigned Replace-tab replacement into *assets_dir* now.

        The three ``_stage_pending_*`` calls a Write makes, in the same order,
        summed into one ``(pending, staged, failures)`` — for a caller that is
        NOT a build but still reads the project folder as the state of the
        user's edits.

        WHY IT IS ITS OWN ENTRY POINT (PAD-121, DragonRR: "If I choose a
        replacement image do I HAVE to write that? ... only writing a new image
        replaces the assets").  A Replace tab holds an assignment in memory,
        mirrored to the folder's ``.staged_changes.json``, and writes it over
        the folder's own file only when a build runs.  The Emulate tab's
        "apply my replaced assets" (PAD-103) computes its override set by
        diffing that folder against the extract baseline, so until a card had
        been built there was nothing there to find: the box was ticked, the
        log said there was nothing to apply, and the run played the stock
        card.  Which is the one outcome the whole feature exists to avoid.

        Runs on the caller's worker thread and logs through the message queue,
        exactly as the write flow's staging does.

        PAD-489 (DragonRR: "no sign of a progress bar, no warning that there
        are a huge number of files to process"): *confirm_cb(work)* is
        handed the :class:`core.staging_work.Work` the videos and pictures
        come to before anything is staged, and a False answer stages nothing
        and returns ``None``.  *progress_cb(kind, i, total, rel)* is the
        video, then the picture staging's own progress (*kind* ``"videos"``
        / ``"pictures"``).

        PAD-1197: *leave_out* is the Emulate tab's "Leave out of this run"
        (``"sounds"``, ``"videos"``, ``"pictures"``...): a kind it names is
        not staged, its picks stay assigned for the next Start or build
        that carries it.
        """
        skip = set(leave_out or ())
        video = ({} if "videos" in skip
                 else self._video_staging(assets_dir) or {})
        image = ({} if "pictures" in skip
                 else self._image_staging(assets_dir) or {})
        if confirm_cb is not None and not confirm_cb(
                self._staging_work(assets_dir, video, image)):
            return None

        def kind(name):
            if progress_cb is None:
                return None
            return lambda i, total, rel="": progress_cb(name, i, total, rel)

        pend_a = ((0, 0, []) if "sounds" in skip
                  else self._stage_pending_audio(assets_dir))
        pend_v = ((0, 0, []) if "videos" in skip else
                  self._stage_pending_video(assets_dir, cancel_cb=cancel_cb,
                                            progress_cb=kind("videos"),
                                            staging=video))
        # cancelled during the videos: the pictures are not begun at all
        pend_i = ((0, 0, []) if "pictures" in skip
                  or (cancel_cb is not None and cancel_cb()) else
                  self._stage_pending_image(assets_dir, cancel_cb=cancel_cb,
                                            progress_cb=kind("pictures"),
                                            staging=image))
        return (pend_a[0] + pend_v[0] + pend_i[0],
                pend_a[1] + pend_v[1] + pend_i[1],
                pend_a[2] + pend_v[2] + pend_i[2])

    def play_project(self, original, assets_dir, lay, log_cb, phase_cb,
                     progress_cb, done_cb):
        """PAD-2770: the open maker's Write for *assets_dir*, made to hand
        what it would put in the update to *lay* (``core/lay_over.py``) for
        the Emulate tab.  Not run yet.  On the UI loop, as a Write is."""
        mfr = self._current_mfr
        kwargs = {}
        if getattr(mfr.capabilities, "audio_loop_inject", False):
            kwargs["loop_names"] = self.window.audio_loop_basenames(assets_dir)
        if getattr(mfr.capabilities, "audio_keep_length_override", False):
            kwargs["keep_full_length_names"] = (
                self.window.audio_keep_full_rels(assets_dir))
        pipeline = mfr.make_write_pipeline(
            original, assets_dir,
            os.path.join(lay.folder, "none", os.path.basename(original)),
            log_cb, phase_cb, progress_cb, done_cb, **kwargs)
        pipeline.lay_over = lay
        want = self._defaults_for_run(assets_dir)
        if want is not None and hasattr(pipeline, "default_settings"):
            pipeline.default_settings = want
        return pipeline

    def _staging_work(self, assets_dir, video, image):
        """PAD-489: what staging :meth:`_video_staging`'s *video* and
        :meth:`_image_staging`'s *image* comes to, counted as the staging
        will see it (under the same colour scope), nothing written."""
        from .core import (colour_profile, convert_ahead, image_slots,
                           video_slots)
        from .core.staging_work import Work
        clips, coloured, pictures = {}, frozenset(), 0
        try:
            with self._colour_assets_scope():
                if video:
                    clips, coloured = video_slots.conversions_due(**video)
                    # PAD-2278: those wait converted, only to be moved in
                    done = convert_ahead.ready(
                        "video", assets_dir, video,
                        colour_profile.active(assets_dir))
                    clips = {r: n for r, n in clips.items() if r not in done}
                    coloured = frozenset(coloured) - done
                if image:
                    pictures = image_slots.pictures_due(
                        image["slots_by_rel"], image["assignments"],
                        assets_dir=assets_dir, keep_size=image["keep_size"],
                        **({"sharpen": image["sharpen"]}
                           if image.get("sharpen") else {}))
                    pictures -= len(convert_ahead.ready(
                        "image", assets_dir, image,
                        colour_profile.active(assets_dir)))
        except Exception:                               # noqa: BLE001
            log.exception("counting the staging")
        return Work(clips=clips, coloured=coloured, pictures=pictures)

    # ------------------------------------------------------------------
    # Revert all changes
    # ------------------------------------------------------------------

    def _start_revert_all(self, assets_dir):
        """Revert every staged edit in *assets_dir* back to the extracted
        originals.  The fast path is instant (restore from the per-edit ``.orig``
        snapshots); any edit made before snapshots existed is re-derived from the
        source card by a per-plugin fallback pipeline."""
        from .core import staged_changes, staged_originals, text_manifest

        if not assets_dir or not os.path.isdir(assets_dir):
            messagebox.showwarning(
                "No assets folder",
                "Pick your modified assets folder first.")
            return
        if not os.path.isfile(os.path.join(assets_dir, ".checksums.md5")):
            messagebox.showwarning(
                "Not an Extract folder",
                "This folder has no .checksums.md5 baseline, so there's nothing "
                "to compare against. Point at the folder Extract produced.")
            return
        # Spell out exactly what's about to happen (which files, and what's NOT
        # touched) — "revert all" was too vague about its scope.
        sc = staged_changes.load(assets_dir)
        n_assign = sum(len(sc.get(k) or {})
                       for k in ("audio", "video", "image"))
        n_text = text_manifest.count_changed(assets_dir)
        bullets = []
        cleared = []
        if n_assign:
            cleared.append("%d staged replacement(s)" % n_assign)
        if n_text:
            cleared.append("%d text edit(s)" % n_text)
        from .core import colour_profile
        if colour_profile.for_project(assets_dir) is not None:
            cleared.append("the color profile")
        from .core import asset_marks
        n_marks = len(asset_marks.load(assets_dir))
        if n_marks:
            cleared.append("%d mark(s) (Checked, Needs work)" % n_marks)
        if cleared:
            bullets.append("  •  clears " + " and ".join(cleared))
        bullets.append("  •  restores every modified file to the original "
                       "version from your Extract")
        bullets.append("  •  leaves your Extract baseline and the source card "
                       "untouched")
        if not messagebox.askyesno(
                "Revert all changes",
                "Revert all changes in:\n\n  %s\n\nThis:\n%s\n\n%s"
                % (assets_dir, "\n".join(bullets), App._undo_words(self, assets_dir))):
            return
        if not App._keep_first(self, assets_dir):
            return

        # Say so in the log right away — the first worker line ("Checking for
        # edits made before snapshots existed…") read like scan noise, and
        # a tester concluded the button did nothing (batch 10).
        self.msg_queue.put(LogMsg(
            "Reverting all changes in %s…" % assets_dir, "info"))
        self.window.begin_revert_view()

        # 1) Clear the in-memory + on-disk assignment state and text edits.
        from .core import history_log
        history_log.record(
            assets_dir,
            "revert  all staged replacements/edits cleared and every "
            "modified file restored to the extract's original")
        # PAD-444: a mode's own copy of a clip is a file the project made; it
        # goes with the record of it (a copy the card already has stays)
        try:
            from .plugins.stern import clip_modes
            clip_modes.remove_copies(assets_dir)
        except Exception:
            pass
        self.window.clear_replace_assignments(assets_dir)
        try:
            text_manifest.revert_all(assets_dir)
        except Exception:
            pass
        try:
            asset_marks.clear(assets_dir)
        except OSError:
            pass
        # 2) Instant snapshot restores (the common, going-forward case).
        try:
            with self._early_paused():
                instant = len(staged_originals.revert_all(assets_dir))
        except Exception:
            instant = 0

        self._active_mode = "write"
        self._revert_active = True
        self._cancel_requested = False
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")
        self.window.set_status("Reverting…")
        threading.Thread(
            target=self._run_revert, args=(assets_dir, instant),
            daemon=True).start()

    def _start_reset(self, assets_dir, kinds):
        """PAD-569: the project menu's Reset… (PAD-576) (asked in its own dialog): the kinds of change
        ticked (:mod:`core.project_reset`) back the way the project was extracted.  Every
        kind is Revert all changes plus the Scenes edits and the project's own modes."""
        from .core import history_log, project_reset

        kinds = project_reset.normalise(kinds)
        if not kinds or not assets_dir or not os.path.isdir(assets_dir)                 or self.window._running:
            return False
        if not App._keep_first(self, assets_dir):
            return False
        everything = len(kinds) == len(project_reset.KEYS)
        labels = ", ".join(project_reset.LABELS[k] for k in kinds)
        self.msg_queue.put(LogMsg(
            "Resetting %s in %s…" % ("everything" if everything else labels, assets_dir),
            "info"))
        self.window.begin_revert_view()
        history_log.record(assets_dir, "reset  %s back as extracted"
                           % ("everything" if everything else labels))
        # the tabs' own picks first: a tab writes what it holds over the sidecar
        self.window.forget_reset(assets_dir, kinds)
        said = project_reset.drop_records(assets_dir, kinds)
        if everything:
            # as Revert all: every Replace tab drops what else it holds of the sidecar
            self.window.clear_replace_assignments(assets_dir)
        try:
            with self._early_paused():
                instant = len(project_reset.restore_snapshots(assets_dir, kinds))
        except Exception:
            instant = 0
        for line in said:
            self.msg_queue.put(LogMsg("Reset: " + line, "info"))
        self._active_mode = "write"
        self._revert_active = True
        self._reset_run = True
        self._cancel_requested = False
        self.window.set_running(True, mode="write")
        self.window.reset_steps(mode="write")
        self.window.set_status("Resetting…")
        threading.Thread(
            target=self._run_revert,
            args=(assets_dir, instant, project_reset.rel_filter(kinds)),
            daemon=True).start()
        return True

    def _run_revert(self, assets_dir, instant_count, keep=None):
        """Worker: find edits with no snapshot (legacy / hand-edited) and, if a
        source card + a plugin fallback are available, re-derive them; otherwise
        report them as needing a re-extract.  Posts a DoneMsg either way.
        *keep* (PAD-569's Reset…): ``rel -> bool``, the changed files to put back."""
        from .core.checksums import all_changed

        log = lambda t, l="info": self.msg_queue.put(LogMsg(t, l))
        prog = lambda c, t, d="": self.msg_queue.put(ProgressMsg(c, t, d))
        try:
            log("Checking for edits made before snapshots existed…", "info")
            remaining = sorted(all_changed(
                assets_dir,
                progress=lambda c, t: prog(c, t, "Checking files…"),
                cancel=lambda: self._cancel_requested,
                quick=True))
            if keep is not None:
                remaining = [rel for rel in remaining if keep(rel)]
        except Exception as e:
            log("Change scan failed (%s); restored snapshots only." % e,
                "warning")
            remaining = []
        if self._cancel_requested:
            self.msg_queue.put(DoneMsg(False, "Revert canceled."))
            return
        if not remaining:
            self.msg_queue.put(DoneMsg(
                True, "Reverted %d change(s) to the extracted originals."
                % instant_count))
            return

        mfr = self._current_mfr
        make = getattr(mfr, "make_revert_pipeline", None)
        source, is_device, override = self._revert_source()
        if make is None or not source:
            log("%d file(s) were changed before per-edit backups existed and "
                "need the source card (or a re-extract) to reset." % len(remaining),
                "warning")
            self.msg_queue.put(DoneMsg(
                True,
                "Reverted %d change(s). %d file(s) predate the per-edit backups "
                "— re-extract the card to reset those." % (instant_count,
                                                           len(remaining))))
            return

        log("Restoring %d file(s) from the source card…" % len(remaining),
            "info")
        log_cb, _phase_cb, progress_cb, done_cb = self._make_callbacks()
        self.pipeline = make(
            source, assets_dir, remaining,
            log_cb, lambda _i: None, progress_cb, done_cb,
            is_device=is_device, partition_override=override)
        self.pipeline.run()   # posts the final DoneMsg via done_cb

    def _revert_source(self):
        """``(source, is_device, partition_override)`` for the revert fallback,
        read from the Write tab's current source selection — the original image
        in Build mode, or the physical card in Direct-SD mode."""
        w = self.window
        if (self._current_mfr is not None
                and self._current_mfr.capabilities.direct_ssd
                and getattr(w, "write_input_source_var", None) is not None
                and w.write_input_source_var.get() == "ssd"):
            dev = (w.write_drive_var.get() or "").strip()
            raw = (w.write_partition_override_var.get() or "").strip()
            override = int(raw) if raw.isdigit() else None
            return (dev, True, override) if dev else ("", True, None)
        src = (w.write_upd_var.get() or "").strip()
        return (src if os.path.isfile(src) else "", False, None)

    # ------------------------------------------------------------------
    # Cancel / Done
    # ------------------------------------------------------------------

    def _cancel(self):
        if self._cancel_requested:
            return                       # one press is enough
        self._cancel_requested = True
        self.window.append_log("Canceling...", "error")
        # Disable the Cancel button + show feedback so the user knows the press
        # registered and doesn't have to keep mashing it; the action button is
        # re-enabled only when the (whole) job actually stops, via set_running.
        self.window.set_cancelling()
        if self.pipeline:
            self.pipeline.cancel()

    def _show_failed_prereqs(self, summary):
        """Turn red, in the Prerequisites strip, every row a run's own check
        found missing (its "Missing prerequisites:" list).  The strip's
        Install Missing button only shows while a row is red, and the start-up
        check can be all green (its passes are remembered) while an Extract
        just failed: the message sent the user to a button that was not there
        (PAD-1966).  Returns the names it turned red."""
        text = str(summary or "")
        if "Missing prerequisites:" not in text:
            return []
        from dataclasses import replace
        from .core.prereqs import PrerequisiteResult
        shown = {r["name"] for r in (self.window.ctx.store.get(
            "shell", "prereqs") or [])} if hasattr(self.window, "ctx") else None
        results = getattr(self, "_prereq_results", None)
        if results is None:
            results = self._prereq_results = {}
        red = []
        for line in text.split("Missing prerequisites:", 1)[1].splitlines():
            m = re.match(r"^  (\S[^:]{0,40}): (.+)$", line)
            if not m:
                continue
            name, message = m.group(1).strip(), m.group(2).strip()
            if shown is not None and name not in shown:
                continue
            old = results.get(name)
            results[name] = (replace(old, ok=False, message=message) if old
                             else PrerequisiteResult(name, False, message))
            self.window.set_prereq_result(
                name, False, message, results[name].install_hint)
            red.append(name)
        return red

    def _show_dead_wsl(self):
        """The run that ended was told its Linux did not start and to click Install Missing: that button only shows
        while a row is red, so the WSL row goes red (PAD-2594).  Returns what the run was told, "" when WSL was fine."""
        from .core import prereqs, wsl_rescue
        text, wsl_rescue.failed_in_run = wsl_rescue.failed_in_run, ""
        if not text:
            return ""
        from .core.prereqs import PrerequisiteResult
        rows = [p for p in tuple(getattr(self._current_mfr, "prerequisites", ()) or ()) if prereqs.probes_wsl(p)]
        rows = [p for p in rows if "WSL" in p.name] or rows[:1]
        if getattr(self, "_prereq_results", None) is None:
            self._prereq_results = {}
        for p in rows:
            hint = getattr(self._prereq_results.get(p.name), "install_hint", "")
            self._prereq_results[p.name] = PrerequisiteResult(p.name, False, text, install_hint=hint)
            self.window.set_prereq_result(p.name, False, text, hint)
        return text

    def _queue_driving(self):
        """Is the window showing the build queue's projects (PAD-2291)?  Then what is on screen is not the user's, and
        is not saved as if it were.  The same for a machine's update built overnight (PAD-2553)."""
        return any(getattr(getattr(self, name, None), "driving", False) for name in ("builds", "overnight"))

    def _job_name(self):
        """What the run that just ended is called in its notice."""
        for flag, name in (("_send_active", "Send"), ("_port_active", "Port"), ("_revert_active", "Revert"),
                           ("_read_card_active", "Card read"), ("_autoname_active", "Auto-name"),
                           ("_flash_run_active", "Card write")):
            if getattr(self, flag, False):
                return name
        return "Extract" if self._active_mode == "extract" else "Build"

    def _job_done(self, success, summary):
        """A run ended: the taskbar button and the notice first (the dialogs of :meth:`_on_done` wait for a click), and a
        queued build goes on to the next one (PAD-2291)."""
        self._name_custom_game(success)
        from .core import wsl_rescue
        if not success and wsl_rescue.failed_in_run and wsl_rescue.failed_in_run not in str(summary):
            summary = "%s\n\n%s" % (summary, wsl_rescue.failed_in_run)      # "running e2fsck failed" is not why
        canceled = bool(getattr(self, "_cancel_requested", False))
        builds, jobs = getattr(self, "builds", None), getattr(self, "jobs", None)
        if builds is not None and builds.owns_run():
            builds.finished(success, summary, canceled)
            return
        overnight = getattr(self, "overnight", None)
        if overnight is not None and overnight.owns_run():
            overnight.finished(success, summary, canceled)
            return
        # a build that goes straight on to the card or the machine is not the end of the job
        goes_on = success and any(getattr(self, flag, False) for flag in (
            "_chain_flash_after_build", "_chain_send_after_build", "_chain_extract_next"))
        if jobs is not None and not goes_on:
            started = getattr(self.window, "_start_time", None)
            jobs.finished(self._job_name(), success, canceled, summary,
                          time.time() - started if started else 0)
        self._on_done(success, summary)

    def _name_custom_game(self, success):
        """PAD-2287: a finished build of a project registered as a custom game carries its name, before
        anything writes or sends it."""
        built, self._custom_game_build = getattr(self, "_custom_game_build", None), None
        if not built or not success:
            return
        folder, output = built
        output = (getattr(getattr(self, "pipeline", None), "output_upd", None)
                  or getattr(getattr(self, "pipeline", None), "output_fun_path", None) or output)
        self._custom_game_last = (folder, output)
        try:
            self.window.games_built(folder, output)
        except Exception:       # noqa: BLE001 - the build itself is fine
            log.exception("could not name the build as a custom game")
            self.window.append_log("PAD could not put the game's name on this build.", "error")

    def _on_done(self, success, summary):
        self.window.end_card(success and not self._cancel_requested)
        if not success and not self._cancel_requested:
            # PAD-2611: before set_running(False) puts the steps back, and before any dialog waits for a click
            self.window.fail_run(summary)
        if not success:
            try:
                self._show_failed_prereqs(summary)
            except Exception:       # noqa: BLE001 - the strip is a courtesy
                log.exception("could not show the failed prerequisites")
        dead_wsl = ""
        try:
            dead_wsl = self._show_dead_wsl()
        except Exception:           # noqa: BLE001 - the strip is a courtesy
            log.exception("could not show the dead WSL")
        # Consume any armed build→flash chain up front: it only fires from
        # the successful-Build branch below, and clearing it here means a
        # failed / cancelled build (or any other run finishing) can never
        # leave a stale flash queued for a later, unrelated success.
        chain_flash = self._chain_flash_after_build
        self._chain_flash_after_build = None
        chain_send = getattr(self, "_chain_send_after_build", None)
        self._chain_send_after_build = None
        # PAD-1887: a flash writes a finished image; the build before it
        # already put the staged defaults in, so its end must not again
        flash_run = getattr(self, "_flash_run_active", False)
        self._flash_run_active = False
        # PAD-1397: a Send's own end - nothing of a build's completion applies
        if getattr(self, "_send_active", False):
            self._send_active = False
            self._last_send = (getattr(self.pipeline, "address", ""), time.monotonic())    # PAD-2601
            self._sends_ended = getattr(self, "_sends_ended", 0) + 1     # PAD-2443: My machines reads builds again
            self.window.set_running(False, mode="write")
            if getattr(self, "_send_kind", "") == "grow":
                # a test card grown on the machine (core/testcard_grow.py): its own words
                self._send_kind = ""
                from .core import testcard_grow
                if self._cancel_requested:
                    self._cancel_requested = False
                    self.window.set_status("Canceled")
                    self.window.append_log("Grow canceled.", "info")
                elif success:
                    self.window.set_phase(len(testcard_grow.GROW_PHASES), mode="write")
                    self.window.set_status("Grown")
                    messagebox.showinfo("Card grown", summary)
                else:
                    self.window.set_status("Grow failed")
                    messagebox.showerror("Grow the card", summary)
                return
            if self._cancel_requested:
                self._cancel_requested = False
                self.window.set_status("Canceled")
                self.window.append_log("Send canceled.", "info")
            elif success:
                from .core import remote_send
                self.window.set_phase(len(remote_send.SEND_PHASES), mode="write")
                self.window.set_status("Sent")
                messagebox.showinfo("Sent to the machine", summary, milestone="Sent to the machine")
            else:
                self.window.set_status("Send failed")
                pipe = self.pipeline
                offer = getattr(pipe, "grow_offer", None)
                if offer:
                    # PAD-1915: the build doesn't fit the machine's game partition, but its SD card has room to
                    # grow it: grow, then send the same image again
                    if messagebox.askyesno("Send to machine", offer, icon="warning"):
                        self.root.after(0, lambda: self._start_send(
                            pipe.image, pipe.address, replace_menu_card=pipe.replace_menu_card, grow_first=True))
                else:
                    messagebox.showerror("Send to machine", summary)
            return
        # Same up-front consume for the Extract Both pair, and for the same
        # reason: a cancelled or failed first card must not leave the second
        # one armed for whatever run finishes next.
        chain_extract = self._chain_extract_next
        self._chain_extract_next = None
        # Port runs (one-click project -> other cards) borrow the write
        # run-state too; their summary is the per-target report and none of
        # the write-completion chaining applies.
        if getattr(self, "_port_active", False):
            self._port_active = False
            self.window.set_running(False, mode="write")
            if self._cancel_requested:
                self._cancel_requested = False
                self.window.set_status("Canceled")
                self.window.append_log(summary, "info")
            else:
                verb, done = getattr(self, "_port_words", ("Port", "Ported"))
                if success:
                    self.window.set_status(done)
                    self.window.append_log(summary, "success")
                    if not (verb == "Update" and getattr(self, "_port_more", False)):
                        messagebox.showinfo(
                            "Port Complete" if verb == "Port"
                            else "%s: done" % verb, summary)
                else:
                    self.window.set_status("%s finished with problems" % verb)
                    messagebox.showwarning("%s finished with problems" % verb,
                                           summary)
            return

        # Revert runs reuse the write run-state but have their own messaging +
        # a post-run rescan (on-disk asset bytes changed under the tabs).
        if getattr(self, "_revert_active", False):
            self._revert_active = False
            word = "Reset" if getattr(self, "_reset_run", False) else "Revert"
            self._reset_run = False
            self.window.set_running(False, mode="write")
            if self._cancel_requested:
                self._cancel_requested = False
                self.window.set_status("Canceled")
                self.window.append_log("Revert canceled.", "info")
            elif success:
                self.window.set_status("Reverted")
                self.window.append_log(summary, "success")
                messagebox.showinfo("%s Complete" % word, summary)
            else:
                self.window.set_status("Failed")
                messagebox.showerror("%s Failed" % word, summary)
            self.window.refresh_after_revert()
            return

        # A card read borrows the extract run-state (it reads a card into a
        # file, so the Extract button is its Cancel) but none of the
        # extract-completion behaviour applies: nothing was extracted, there's
        # no assets folder to stamp or re-scan, and "Extract completed" for a
        # card backup reads as the wrong thing having happened.
        if getattr(self, "_read_card_active", False):
            self._read_card_active = False
            if success and self._current_run_is_direct_ssd \
                    and sys.platform == "darwin":
                self.window.acknowledge_macos_fda()   # raw read proves FDA
            self._current_run_is_direct_ssd = False
            self.window.set_running(False, mode="extract")
            if self._cancel_requested:
                self._cancel_requested = False
                self.window.set_status("Canceled")
                self.window.append_log("Card read canceled.", "info")
            elif success:
                # Past the last chip, so every step shows green rather than
                # leaving the final one stuck on "active" (same trick the
                # normal done-path uses).
                self.window.set_phase(
                    len(getattr(self._current_mfr, "read_card_phases", ())
                        or ()), mode="extract")
                self.window.set_status(
                    time.strftime("Completed at %I:%M %p").replace(" 0", " "))
                self.window.set_progress(1, 1, mode="extract")
                self.window.append_log(summary, "success")
                messagebox.showinfo("Machine logs saved" if getattr(self, "_read_card_logs", False)
                                    else "Card image saved", summary)
            else:
                self.window.set_status("Failed")
                messagebox.showerror("Machine logs not saved" if getattr(self, "_read_card_logs", False)
                                     else "Card Read Failed", summary)
            # Put the tab's own phase row back (this run swapped in its own).
            self.window._refresh_extract_phases()
            return

        # Auto-name now (PAD-460) borrows the extract run-state as well, and
        # extracted nothing either: no source to stamp, no "Extract completed"
        # line, and a failure is not an "Extract Failed".
        if self._autoname_active:
            self._autoname_active = False
            self.window.set_running(False, mode="extract")
            # the sounds were renamed under the Replace tabs: scan them again
            self.window.invalidate_asset_scans()
            if self._cancel_requested:
                self._cancel_requested = False
                self.window.set_status("Canceled")
                self.window.append_log("Auto-name canceled.", "info")
            elif success:
                self.window.set_phase(
                    len(getattr(self.window, "_phases", {}).get(
                        "extract", ())), mode="extract")
                self.window.set_status(
                    time.strftime("Completed at %I:%M %p").replace(" 0", " "))
                self.window.set_progress(1, 1, mode="extract")
                self.window.append_log(summary, "success")
            else:
                self.window.set_status("Failed")
                messagebox.showerror("Auto-name Failed", summary)
            return

        is_extract = self._active_mode == "extract"
        # Snapshot the run's wall-clock now — set_running(False) below clears
        # the window's timer state.  Covers the whole chain (extract +
        # auto-name follow-ups) because chained jobs never restart the clock.
        run_elapsed = None
        if self.window._start_time is not None:
            run_elapsed = time.time() - self.window._start_time
        # On success, advance the phase indicator past the last phase
        # so every step shows green instead of leaving the final
        # phase stuck on "active" (blue) forever.  set_phase walks
        # labels and marks any with index < target as green; passing
        # len(phases) makes the comparison true for every label.
        if success and self._current_mfr is not None:
            phases = (self._current_mfr.extract_phases if is_extract
                      else self._current_mfr.write_phases)
            if phases:
                self.window.set_phase(len(phases), mode=self._active_mode)
        # PAD-754: the first card written on this install opens the Animal
        # shelters window once - the moment the app has just paid off is
        # the one time to ask people to give some of that to a shelter.
        if success and self._active_mode == "write":
            note = getattr(self.window, "note_card_written", None)
            if note is not None:
                note()
        # Empirical FDA proof: if a Direct-SSD run just completed
        # successfully on macOS, Full Disk Access must be in order
        # for every helper involved.  Auto-dismiss the banner so the
        # warning matches reality going forward.  We do this on the
        # FIRST success; idempotent on subsequent runs.
        import sys as _sys
        if (success and self._current_run_is_direct_ssd
                and _sys.platform == "darwin"):
            self.window.acknowledge_macos_fda()
        self._current_run_is_direct_ssd = False
        # Stamp the output folder with the source image's identity so the
        # Replace/Write tabs can warn if that image is later swapped/reverted
        # on disk while these assets are still being edited.  File inputs only;
        # write_extract_source no-ops on device paths.
        # Batch 19 hydrate bracket: a successful re-extract of an archived
        # project gets its set-aside edits moved back OVER the fresh
        # content; on failure/cancel they stay safe in .hydrate/ and the
        # project stays archived, so the next open offers the hydrate again
        # (pre_hydrate is first-move-wins — a re-run can't lose edits).
        pending_hydrate = getattr(self, "_pending_post_hydrate", None)
        self._pending_post_hydrate = None
        if is_extract and pending_hydrate:
            from .core import project_ops
            if success:
                try:
                    restored = project_ops.post_hydrate(pending_hydrate)
                    self.window.append_log(
                        "Project hydrated: %d edited file(s) restored over "
                        "the fresh extraction." % restored, "success")
                except OSError as e:
                    self.window.append_log(
                        "Hydrate: couldn't restore the set-aside edits "
                        "(%s) — they are still in %s." % (
                            e, os.path.join(pending_hydrate,
                                            project_ops.HYDRATE_DIR)),
                        "error")
            else:
                self.window.append_log(
                    "Hydrate incomplete — the project stays archived; its "
                    "edited files are safe in .hydrate\\. Extract again to "
                    "finish.", "error")
        if is_extract and success and self._last_extract_io:
            in_path, out_path = self._last_extract_io
            write_extract_source(out_path, in_path)
            # PAD-2108: the ignore file (and the repository) the project's pick asks for
            from .core import project_vcs
            vcs_var = getattr(self.window, "vcs_var", None)
            threading.Thread(
                target=project_vcs.apply,
                args=(out_path, vcs_var.get() if vcs_var else project_vcs.DEFAULT,
                      lambda t, l: self.window.append_log(t, l)),
                daemon=True, name="extract-vcs").start()
            mfr = self._current_mfr
            if os.path.isfile(in_path):
                # Off-thread: the probes open the multi-GB image, and this
                # is the UI thread.
                threading.Thread(
                    target=self._record_extract_facts_shown,
                    args=(in_path, out_path, mfr,
                          lambda t, l: self.window.append_log(t, l)),
                    daemon=True).start()
            # The assets folder was pointed at this output dir at extract START
            # (before it held any files), so any Replace-tab scan triggered in
            # the meantime stamped a stale/empty cache for this exact path.
            # Clear the stamps so the next tab visit re-scans the now-populated
            # folder instead of trusting the path-keyed short-circuit.
            self.window.invalidate_asset_scans()
            # Grey Extract out until a new run would differ (PAD-206).
            note = getattr(self.window, "note_extract_done", None)
            if note is not None:
                note(in_path, out_path)
        self._last_extract_io = None
        # PAD-251: a Write that built this project's scene edits is "the last saved state" the
        # Scenes tab can go back to (edits are kept as they are made; there is no Save)
        built_from = getattr(self, "_scene_edits_run", None)
        self._scene_edits_run = None
        kept, self._built_point = getattr(self, "_built_point", None), None
        if success and not self._cancel_requested and built_from and not is_extract:
            if kept:
                try:
                    from .core import time_machine
                    time_machine.mark(kept[0], kept[1], "Built a card")
                except Exception:                               # noqa: BLE001
                    pass
            try:
                from .plugins.stern import scene_edit as _scene_edit
                if os.path.isdir(os.path.join(built_from, *_scene_edit.RELDIR)):
                    _scene_edit.mark_built(built_from)
            except Exception:                                   # noqa: BLE001
                pass
        self.window.set_running(False, mode=self._active_mode)
        if self._cancel_requested:
            # User cancelled — don't dress it up as a failure with a scary
            # error modal; just note it and reset.
            self._cancel_requested = False
            self.window.set_status("Canceled")
            self.window.append_log("Canceled.", "info")
        elif success:
            # "Completed at 2:45 PM" beats a bare "Complete!" — the status
            # persists across tab switches, and a timestamp reads as a
            # finished past event instead of something maybe still running
            # (feedback batch 14).  Park the bar at 100% too; it used to
            # freeze wherever the last progress callback left it.
            self.window.set_status(
                time.strftime("Completed at %I:%M %p").replace(" 0", " "))
            self.window.set_progress(1, 1, mode=self._active_mode)
            if is_extract:
                # No modal for extraction — the per-asset progress already
                # scrolls by in the log, so a blocking popup just gets in the
                # way of dismissing it.  Drop the summary into the log instead,
                # closed out by an unambiguous "fully done" line (a tester).
                self.window.append_log(summary, "success")
                if run_elapsed is not None:
                    h, rem = divmod(int(run_elapsed), 3600)
                    m, s = divmod(rem, 60)
                    self.window.append_log(
                        f"Extract completed. Total time: "
                        f"{h:02d}:{m:02d}:{s:02d}.", "success")
                if chain_extract:
                    # Compare's Extract Both: card A is done, card B is next.
                    # after(0, ...) so this _on_done fully unwinds (run state
                    # cleared, queue drained) before the second run re-arms
                    # it — the build->flash chain's rule, same reason.
                    in_b, out_b = chain_extract
                    self.window.append_log(
                        "Extract Both: first card done — starting the second "
                        "(%s)…" % os.path.basename(in_b), "info")
                    self.root.after(
                        0, lambda: self._run_chained_extract(in_b, out_b))
                else:
                    self.window.milestone("Extract finished")
            else:
                self.window.append_log(summary, "success")
                if run_elapsed is not None:
                    h, rem = divmod(int(run_elapsed), 3600)
                    m, s = divmod(rem, 60)
                    self.window.append_log(
                        f"Write completed. Total time: "
                        f"{h:02d}:{m:02d}:{s:02d}.", "success")
                # Bake in the auto-apply Default Settings preset, if any, so a
                # user who set it up never has to revisit the Defaults tab.
                # (PAD-2140: a non-Stern Write set it when it took the values,
                # and drops the pipeline's when it couldn't write them)
                # parity: dispatch, Stern bakes defaults after the build, other makers inside it
                self._defaults_baked = bool(
                    getattr(self, "_defaults_baked", False)
                    and getattr(self._current_mfr, "key", "") != "stern"
                    and getattr(self.pipeline, "default_settings", None))
                if not flash_run:
                    self._apply_active_preset_to_build()
                    # Then the folder's staged settings (Defaults tab "Apply
                    # at Next Build") — applied second so an explicit staging
                    # wins over the standing preset on any overlapping setting.
                    self._apply_staged_settings_to_build()
                if self._defaults_baked:
                    self._note_defaults_on_machine()
                fails = self._staging_failures
                from .core import not_written
                off_card, whys = not_written.take()
                if off_card:
                    # the copy into the card failed: a blocking heads-up too, before a chained flash
                    summary = "%s\n\n%s" % (summary, not_written.text(off_card, whys))
                    self.window.append_log(not_written.text(off_card, whys), "error")
                elif dead_wsl:
                    # nothing is missing, but not all of it is what was asked for
                    summary = ("%s\n\n⚠ WSL did not start, so this build was made without it. A video too big for "
                               "its place was re-encoded to fit, at lower quality, and longer text may have been "
                               "left out. The log says which.\n\n%s" % (summary, dead_wsl))
                if (off_card or dead_wsl) and not fails:
                    messagebox.showwarning("Update built, but some files are not on the card" if off_card
                                           else "Update built without WSL", summary)
                elif fails:
                    # The build succeeded but some assigned replacements
                    # couldn't be applied — surface them so the user knows
                    # those slots still play their original asset (instead of
                    # quietly shipping a partially-unmodified image).  When a
                    # flash is chained, this stays a blocking heads-up BEFORE
                    # the card gets written.
                    messagebox.showwarning(
                        "Update built — some replacements were skipped",
                        f"{summary}\n\n"
                        f"⚠ {len(fails)} assigned replacement(s) could NOT be "
                        f"applied and were left unchanged (those slots will "
                        f"play/show their original asset):\n\n"
                        f"{self._failure_lines(fails)}\n\n"
                        f"{self._noop_stage_hint()}")
                elif not chain_flash and not chain_send:
                    messagebox.showinfo(
                        "Write Complete", summary,
                        milestone="Card ready" if flash_run else "Build finished")
                if chain_send:
                    # PAD-1397: Write tab's Send to machine - the fresh build goes over the network instead
                    address, image_path = chain_send
                    # PAD-2157: a Pinball Brothers build from a restore image names its update itself
                    # (a Barrels of Fun one its .fun)
                    image_path = (getattr(getattr(self, "pipeline", None), "output_upd", None)
                                  or getattr(self.pipeline, "output_fun_path", None) or image_path)
                    self.window.append_log("Build complete — sending its changes to the machine...", "info")
                    self.root.after(0, lambda: self._start_send(image_path, address))
                if chain_flash:
                    # Build / flash dialog, both sections ticked: chain the
                    # freshly-built image straight onto the card.  No "Write
                    # Complete" modal in between (the flash has its own
                    # completion) — the log carries the hand-off.  after(0,…)
                    # lets this _on_done fully unwind (set_running state,
                    # queue drain) before the flash re-arms the run state.
                    device_path, image_path, verify = chain_flash[:3]
                    # a 4th: keep the card's settings and scores (PAD-736)
                    keep = ({"keep_data": True} if chain_flash[3:4] == (True,)
                            else {})
                    # a 5th: check the whole card (PAD-2457)
                    if chain_flash[4:5] == (True,):
                        keep["full_check"] = True
                    self.window.append_log(
                        "Build complete — writing the fresh image onto the "
                        "card...", "info")
                    self.root.after(0, lambda: self._start_flash_image(
                        image_path, device_path, verify=verify, **keep))
        else:
            self.window.set_status("Failed")
            title = "Extract Failed" if is_extract else "Write Failed"
            if is_extract or not self._offer_bigger_card(chain_flash):
                messagebox.showerror(title, summary)
        # Clear staging-failure state so it never leaks into a later run.
        self._staging_failures = []

    #: the SD card sizes said Yes to since the user last started a Write
    _card_sizes_tried = []

    def _offer_bigger_card(self, chain_flash=None):
        """A build refused because it doesn't fit the card's games partition
        (Stern Spike 2, PAD-176; Spike 3, PAD-2509) where a bigger SD card size would fit it:
        ask once, in place of the Write Failed dialog, whether to build for
        that size.  Yes sets the Write tab's SD card size (saved, like the
        user choosing it) and starts the same build again, with the flash it
        was chained to, if any (the flash refuses a card too small for the
        image before writing anything).  No keeps the size, and the refusal
        above in the log says what else would fit.  True when asked.

        Simon (2026-12-23): a size said Yes to is not asked about again by the
        builds that Yes starts (:attr:`_card_sizes_tried`): one refused for
        that same size all the same is a Write Failed, not a loop."""
        refusal = (getattr(self, "_space_refusal", None)
                   or getattr(getattr(self, "pipeline", None),
                              "card_size_refusal", None))
        self._space_refusal = None
        if refusal is None:
            return False
        from .plugins.stern import card_size as cs
        offer = cs.bigger_card_offer(refusal)
        if offer is None:
            return False
        current, fits = offer
        if fits in self._card_sizes_tried:
            return False
        if not messagebox.askyesno("SD card size",
                                   cs.offer_question(current, fits)):
            self.window.append_log(
                "Not built: the SD card size stays %s. To fit it, use fewer "
                "or smaller replacements."
                % (cs.words(current) or "the original's own"), "info")
            return True
        # From the smaller 16 GB card of a 16 GB original (PAD-465), the size
        # that fits is the original's own: that is "Same as the original",
        # not a 16 GB choice that would stay saved and grow the next 8 GB one
        choice, said = fits, "%s" % cs.words(fits)
        try:
            if refusal.target_for(self.window.write_upd_var.get().strip(),
                                  fits) is None:
                choice, said = "", "the original's own (%s)" % cs.words(fits)
        except (cs.CardSizeError, OSError):
            pass
        self._card_sizes_tried = self._card_sizes_tried + [fits]
        self.window.write_card_size_var.set(choice)     # saved and applied
        self.window.append_log(
            "SD card size is now %s; building again." % said, "info")
        device = chain_flash[0] if chain_flash else None
        verify = chain_flash[2] if chain_flash else True
        keep = ({"chain_flash_keep_data": True}
                if chain_flash and chain_flash[3:4] == (True,) else {})
        if chain_flash and chain_flash[4:5] == (True,):
            keep["chain_flash_full_check"] = True
        self.root.after(0, lambda: self._start_write(
            chain_flash_device=device, again=True,
            chain_flash_verify=verify, **keep))
        return True

    # ------------------------------------------------------------------
    # Update check
    # ------------------------------------------------------------------

    def _check_for_update(self):
        """Auto-run update check at startup (silent if up-to-date).

        Result lands as a prominent banner at the top of the window
        (``show_update_banner``) instead of in the per-manufacturer
        log panel — the old per-mfr log placement coupled the update
        notice to whichever manufacturer was selected, and the
        notice would scroll off or disappear when the user switched
        plugins.  The banner persists across picker ↔ working-view
        transitions and is dismissible per-session.

        Stays silent when the user is already on the latest version
        — this is the *background* check; users who want explicit
        confirmation either way click the "Check for updates" button,
        which calls :meth:`_check_for_update_now` instead.
        PAD_UI_NO_UPDATE_CHECK=1 (captures, tests) turns it off.
        """
        if os.environ.get("PAD_UI_NO_UPDATE_CHECK"):
            return
        self._run_update_check(show_up_to_date_toast=False)

    def _schedule_update_recheck(self):
        """(Re-)arm the repeating background update check.

        A session left open for days only ever checked once, at startup, so a
        release published while the app was running went unnoticed until the
        user opened the gear and asked (a tester, batch 34).  The interval is
        the ⚙ "Check automatically" setting; 0 means startup only.

        Armed from :meth:`_handle_update_check_result`, so the gap is measured
        from the last ANSWER rather than from launch — a check that had to wait
        on a slow network doesn't stack up behind the next one — and re-armed
        when the setting changes.
        """
        after_id = getattr(self, "_update_recheck_after", None)
        self._update_recheck_after = None
        if after_id:
            try:
                self.root.after_cancel(after_id)
            except ValueError:
                pass
        try:
            hours = int(self.window.update_interval_var.get())
        except (AttributeError, ValueError):
            return
        if hours <= 0:
            return
        try:
            self._update_recheck_after = self.root.after(
                hours * 3600 * 1000, self._recheck_for_update)
        except RuntimeError:
            pass                       # window gone

    def _recheck_for_update(self):
        """The timer firing: same silent check as startup (which re-arms)."""
        self._update_recheck_after = None
        self._check_for_update()

    def _on_update_interval_change(self, hours):
        """Persist the ⚙ "Check automatically" pick and re-arm the timer."""
        from .webui.update_interval import (UPDATE_INTERVAL_CHOICES,
                                            normalize_update_interval)
        hours = normalize_update_interval(hours)
        self._settings["update_check_hours"] = hours
        self._save_settings()
        label = dict(UPDATE_INTERVAL_CHOICES).get(hours, str(hours))
        self.window.append_log(
            "Automatic update check: %s." % label.lower(), "info")
        self._schedule_update_recheck()

    def _on_old_versions_change(self, keep):
        """Persist the ⚙ Updates > Old versions pick and apply it now
        (PAD-937)."""
        from .core.old_versions import (OLD_VERSIONS_CHOICES,
                                        normalize_old_versions)
        keep = normalize_old_versions(keep)
        self._settings["old_versions_keep"] = keep
        self._save_settings()
        label = dict(OLD_VERSIONS_CHOICES).get(keep, str(keep))
        self.window.append_log(
            "Old versions of PAD: %s." % label.lower(), "info")
        self._prune_old_versions()

    def _prune_old_versions(self, installers=False):
        """Delete what earlier updates left behind (PAD-937): old AppImages
        past the ⚙ Old versions pick and, with ``installers`` (at startup),
        the temp folder's old setup exes and disk images.  Off the main
        thread (a slow home folder); each deleted file is logged."""
        from .core import old_versions
        keep = old_versions.normalize_old_versions(
            self._settings.get("old_versions_keep"))
        current = old_versions.running_appimage()

        def _run():
            deleted, failed = [], []
            keys_line = None
            if installers and sys.platform == "win32" and                     update_slots.installed_app_dir():
                # PAD-1961: the Key Server back on this version, before the
                # old version's folder (an old one may run from it) goes
                try:
                    from .keyserver import core as keyserver
                    keys_line = keyserver.restart_after_update(__version__)
                except Exception:                       # noqa: BLE001
                    pass
            jobs = [lambda: old_versions.prune_old_appimages(
                current, __version__, keep)]
            if installers:
                jobs.append(
                    lambda: old_versions.prune_old_installers(__version__))
                # PAD-1024: the version a blue-green swap replaced
                app_dir = update_slots.installed_app_dir()
                if app_dir:
                    jobs.append(lambda: update_slots.clear_leftovers(
                        app_dir, __version__))
            for fn in jobs:
                try:
                    d, f = fn()
                except Exception as e:                  # noqa: BLE001
                    d, f = [], [("", str(e))]
                deleted += d
                failed += f

            def _report():
                if keys_line:
                    self.window.append_log(keys_line, "info")
                for path in deleted:
                    self.window.append_log(
                        "Deleted an old version of PAD: %s" % path, "info")
                for path, err in failed:
                    self.window.append_log(
                        "Couldn't delete an old version of PAD%s: %s" % (
                            " (%s)" % path if path else "", err), "warning")
            if deleted or failed or keys_line:
                try:
                    self.root.after(0, _report)
                except RuntimeError:
                    pass                   # window gone
        threading.Thread(target=_run, daemon=True,
                         name="prune-old-versions").start()

    def _prune_payload_cache(self):
        """Delete emulator downloads this version no longer pins (PAD-1595):
        a runtime re-cut used to leave its ~400 MB tarball behind for good.
        Off the main thread; one log line says what went."""
        from .core import payloads

        def _run():
            try:
                lines = payloads.prune_summary(*payloads.prune_cache())
            except Exception as e:                      # noqa: BLE001
                lines = ["Couldn't tidy the emulator downloads: %s" % e]

            def _report():
                for line in lines:
                    self.window.append_log(
                        line, "warning" if line.startswith("Couldn't")
                        else "info")
            if lines:
                try:
                    self.root.after(0, _report)
                except RuntimeError:
                    pass                   # window gone
        threading.Thread(target=_run, daemon=True,
                         name="prune-payload-cache").start()

    def _schedule_autosave(self):
        """(Re-)arm the ⚙ "Save automatically" timer (PAD-541).

        What it saves is :meth:`_save_session_state`, the quit's save: the
        open project's anchor (only the fields that changed) and the
        settings.  Edits to the files themselves never waited for it.  Re-armed
        after each save and when the setting changes; ``0`` leaves it off.
        """
        after_id = getattr(self, "_autosave_after", None)
        self._autosave_after = None
        if after_id:
            try:
                self.root.after_cancel(after_id)
            except ValueError:
                pass
        try:
            minutes = int(self.window.autosave_interval_var.get())
        except (AttributeError, ValueError):
            return
        if minutes <= 0:
            return
        try:
            self._autosave_after = self.root.after(
                minutes * 60 * 1000, self._autosave)
        except RuntimeError:
            pass                       # window gone

    def _autosave(self):
        """The timer firing: the quit's save, then the next one armed."""
        self._autosave_after = None
        self._save_session_state()
        self._schedule_autosave()

    def _on_autosave_interval_change(self, minutes):
        """Persist the ⚙ "Save automatically" pick and re-arm the timer."""
        from .webui.autosave_interval import (AUTOSAVE_INTERVAL_CHOICES,
                                              normalize_autosave_interval)
        minutes = normalize_autosave_interval(minutes)
        self._settings["autosave_minutes"] = minutes
        self._save_settings()
        label = dict(AUTOSAVE_INTERVAL_CHOICES).get(minutes, str(minutes))
        self.window.append_log("Save automatically: %s." % (
            label[0].lower() + label[1:]), "info")
        self._schedule_autosave()

    def _check_for_update_now(self):
        """User-triggered "Check for updates" button click.

        Same fetch as the startup auto-check but with two UX
        affordances: the button reads "Checking…" while the request
        is in flight (so the user knows the click was received), and
        when the response says "no newer version", we pop a "you're
        on the latest" modal so the user has feedback either way.
        Also useful for local dev — flipping ``__version__`` to an
        older string lets you exercise the banner code path on
        demand without restarting the app.
        """
        self._run_update_check(show_up_to_date_toast=True)

    def _run_update_check(self, *, show_up_to_date_toast):
        """Shared worker for the auto / manual update checks."""
        mfr_repo = (self._current_mfr.update_repo
                    if self._current_mfr else None)
        if show_up_to_date_toast:
            self.window.set_update_check_running(True)
        # Mirror the check into the log too (David) — the startup check runs
        # while the picker is showing, so these lines are buffered and land
        # in the first manufacturer log that opens.
        self.window.append_log("Checking for updates...", "info")

        def _run():
            publishing = []      # version withheld because assets are
            missing = []         # still uploading (see _release_ready);
            try:                 # missing: its build failed (PAD-1919)
                result = check_for_update(__version__, repo=mfr_repo,
                                          not_ready_cb=publishing.append,
                                          no_installer_cb=missing.append)
                failed = None
            except Exception as e:
                # Keep the real error — v0.41 and earlier reduced every
                # failure to "couldn't reach GitHub", which hid the actual
                # macOS cause (no CA roots -> CERTIFICATE_VERIFY_FAILED)
                # and made field reports undiagnosable.
                result, failed = None, f"{type(e).__name__}: {e}"
            try:
                self.root.after(
                    0, self._handle_update_check_result,
                    result, show_up_to_date_toast, failed,
                    publishing[0] if publishing else None,
                    missing[0] if missing else None)
            except RuntimeError:
                # The app closed while the check was in flight.  There is
                # nothing left to tell, and raising here only surfaces as a
                # stray worker-thread traceback at shutdown.
                pass
        threading.Thread(target=_run, daemon=True).start()

    def _handle_update_check_result(self, result, show_up_to_date_toast,
                                    failed=None, publishing=None,
                                    missing=None):
        """Main-thread continuation of the update check.  *missing* is a
        newer version out for hours with no installer for this computer
        (its build failed, PAD-1919)."""
        self.window.set_update_check_running(False)
        # Next automatic check is timed from here — see _schedule_update_recheck.
        self._schedule_update_recheck()
        if result:
            version, url, _notes, installer = result
            self._offer_update(version, url, installer)
            self.window.append_log(
                f"Update available: v{version} (you're on v{__version__}).",
                "success")
            self.window.append_log_link(f"  Download: {url}", url)
            if publishing and publishing != version:
                # PAD-1697: offered the newest release that is ready while a
                # newer one's download for this computer is still uploading
                self.window.append_log(
                    f"v{publishing} is out too, but its download for this "
                    "computer is still being built - the app will offer it "
                    "once it's up.", "info")
            if missing and missing != version:
                self.window.append_log(
                    f"v{missing} is out too, but it has no download for this "
                    "computer.", "info")
        elif failed:
            # Network/API error — don't claim "up to date" when we couldn't
            # actually check.
            self.window.append_log(
                f"Update check failed — couldn't reach GitHub ({failed}).",
                "error")
            if show_up_to_date_toast:
                messagebox.showwarning(
                    "Update check failed",
                    "Couldn't reach GitHub to check for updates.\n"
                    "Check your internet connection and try again.\n\n"
                    f"Details: {failed}")
        elif publishing:
            # A newer release exists but its installers are still
            # uploading — don't banner a download that isn't there, and
            # don't claim "up to date" either.
            self.window.append_log(
                f"Update v{publishing} is being published — the download "
                "isn't ready yet. The app will announce it once it is.",
                "info")
            if show_up_to_date_toast:
                messagebox.showinfo(
                    "Update on its way",
                    f"Version {publishing} was just published and its "
                    "installers are still uploading.\n\n"
                    "Check again in a few minutes.")
        elif missing:
            # PAD-1919: the newer release went out hours ago and its
            # installer for this computer never came (its build failed).
            # "Being published" would promise a download for days.
            self.window.append_log(
                f"v{missing} is out, but it has no download for this "
                f"computer. You're on the newest version that has one "
                f"(v{__version__}).", "info")
            if show_up_to_date_toast:
                messagebox.showinfo(
                    "No download for this computer",
                    f"Version {missing} is out, but it has no download for "
                    "this computer.\n\n"
                    f"You're on the newest version that has one "
                    f"(v{__version__}).")
        else:
            self.window.append_log(
                f"You're on the latest version (v{__version__}).", "info")
            if show_up_to_date_toast:
                self.window.show_up_to_date_toast()

    # ------------------------------------------------------------------
    # Background download (PAD-1024)
    #
    # daveyvandy: "One button push to restart the app and it quickly loads the
    # new version.  Background downloads / installs to speed things up.
    # Opt-out controls for the nerds."  The install itself was already one
    # silent step (_launch_downloaded_installer); what made an update slow was
    # the download window it sat behind - a few hundred MB, watched.  So the
    # check now fetches the update as soon as it finds one, while the user
    # works, and the banner's one button becomes Restart to update.  ⚙
    # Updates > Download and install updates in the background turns it off,
    # and the update then waits for Install update as before.
    #
    # And installs it in the background too, blue-green (David: "can we do
    # like a blue-green where it installs in the background as well").  On an
    # installed Windows copy the setup exe installs the new version into a
    # sibling folder while this one runs, and Restart to update only swaps the
    # two folders (core/update_slots.py); on macOS the new bundle is copied
    # out of the disk image beside this one and Restart only swaps bundles.
    # Either one failing leaves Restart to update running the downloaded
    # installer as before.
    # ------------------------------------------------------------------

    def _auto_download_on(self):
        return bool(self._settings.get(AUTO_DOWNLOAD_KEY,
                                       AUTO_DOWNLOAD_DEFAULT))

    def _offer_update(self, version, url, installer):
        """The check found *version*: banner it, and with the background
        switch on, start fetching it."""
        self._update_offer = (version, url, installer)
        self._update_offer_at = time.monotonic()
        bg = getattr(self, "_bg_update", None)
        if bg and bg["version"] == version:
            # a re-check finding the same version: the download already
            # running (or done) is the answer
            self._show_background_update(bg)
            return
        if bg:
            # a newer release since: the older one is not worth finishing
            bg["cancel"].set()
            self._bg_update = None
        if installer is None or not self._auto_download_on():
            self.window.show_update_banner(version, url, installer=installer)
            return
        self._start_background_update(version, url, installer)

    def _show_background_update(self, bg):
        self.window.show_update_banner(
            bg["version"], bg["url"], installer=bg["installer"],
            stage=bg["stage"], pct=bg["pct"],
            pending=getattr(self, "_restart_pending", None))

    def _start_background_update(self, version, url, installer):
        """Fetch *installer* off the main thread into the place the Install
        click would have put it.  A whole copy already there (an earlier run
        downloaded it and the user quit instead of restarting) is used as it
        is, once its digest checks out."""
        dest = os.path.join(self._update_download_dir(installer),
                            installer["name"])
        bg = {"version": version, "url": url, "installer": installer,
              "path": dest, "stage": "downloading", "pct": None,
              "cancel": threading.Event(), "staged": None,
              "how": self._staging_for(installer)}
        # PAD-1646: where the new version is got ready - beside the app
        # when this run is elevated, else in the user's own folder
        bg["stage_dir"] = (self._stage_dir() if bg["how"] == "windows"
                           else None)
        self._bg_update = bg
        self._show_background_update(bg)
        total = int(installer.get("size") or 0)
        last = [-5]

        def _post(fn, *args):
            try:
                self.root.after(0, fn, *args)
            except RuntimeError:
                pass                       # window gone

        def _progress(done):
            if not total:
                return
            pct = min(100, int(done * 100 / total))
            if pct >= last[0] + 5:         # the banner redraws every 5 %
                last[0] = pct
                _post(self._background_update_progress, bg, pct)

        def _run():
            reused = False
            if bg["how"] == "windows" and installer.get("delta"):
                # PAD-1519: from the changed files alone when the release
                # publishes its file list; anything in the way of that is
                # the setup exe's turn, below
                try:
                    staged, note = self._stage_update_from_changes(bg, _post)
                except InterruptedError:
                    return
                if staged:
                    _post(self._background_update_ready, bg, False, staged,
                          None, note)
                    return
                if bg["cancel"].is_set():
                    return
                _post(self._background_update_downloading, bg, note)
            try:
                if staged_update_ok(dest, installer):
                    reused = True
                elif (installer.get("kind") in ("appimage", "macos-dmg")
                        and installer.get("delta")):
                    # PAD-2652: the same on a Mac and Linux
                    ok, staged, note = self._make_update_from_changes(
                        bg, _post)
                    if ok:
                        _post(self._background_update_ready, bg, False,
                              staged, None, note)
                        return
                    if bg["cancel"].is_set():
                        return
                    _post(self._background_update_downloading, bg, note)
                if not reused:
                    download_installer(
                        installer["url"], dest,
                        expected_sha256=installer.get("sha256"),
                        expected_size=installer.get("size"),
                        progress_cb=_progress, cancel_cb=bg["cancel"].is_set)
            except InterruptedError:
                return                     # replaced, or switched off
            except Exception as e:                      # noqa: BLE001
                _post(self._background_update_failed, bg,
                      f"{type(e).__name__}: {e}")
                return
            staged = err = None
            if bg["how"]:
                _post(self._background_update_installing, bg)

                def _installed(pct):
                    _post(self._background_update_progress, bg, pct,
                          "installing")
                try:
                    staged, err = self._stage_update(bg, _installed)
                except InterruptedError:
                    return
                except Exception as e:                  # noqa: BLE001
                    staged, err = None, f"{type(e).__name__}: {e}"
            _post(self._background_update_ready, bg, reused, staged, err)
        threading.Thread(target=_run, daemon=True,
                         name="update-download").start()
        self.window.append_log(
            f"Downloading v{version} in the background...", "info")

    def _background_update_progress(self, bg, pct, stage="downloading"):
        """How far the background download - or, with *stage*
        ``"installing"``, the background install (PAD-1029) - is."""
        if getattr(self, "_bg_update", None) is not bg or bg["stage"] != stage:
            return
        bg["pct"] = pct
        self._show_background_update(bg)

    def _staging_for(self, installer):
        """How this copy can install *installer* in the background:
        ``"windows"`` (an installed copy and the setup exe), ``"macos"``
        (the disk image), or None - the download is all there is to do
        ahead (an AppImage, a source checkout)."""
        kind = (installer or {}).get("kind")
        app_dir = update_slots.installed_app_dir()
        if kind == "windows-installer" and app_dir:
            # PAD-1563: the app starts unelevated, and the copy beside the
            # install (Program Files) needs Administrator.  PAD-1646: so an
            # unelevated run gets the version ready in the user's own
            # folder (core/update_slots.user_stage_dir), from the changed
            # files - the setup exe asks for Administrator to run at all -
            # and the Restart click asks once, for the swap.  With no such
            # folder or no file list, the setup exe at the click as before
            from .core.admin import is_admin
            if not is_admin() and not (
                    installer.get("delta")
                    and update_slots.user_stage_dir(app_dir)):
                return None
            return "windows"
        if kind == "macos-dmg" and sys.platform == "darwin":
            return "macos"
        return None

    def _stage_dir(self):
        """The folder this run gets a new version ready in (Windows):
        ``<app>.next`` when elevated, else the user's own staging folder
        (PAD-1646)."""
        from .core.admin import is_admin
        app_dir = update_slots.installed_app_dir()
        if not app_dir:
            return None
        if is_admin():
            return update_slots.next_dir(app_dir)
        return update_slots.user_stage_dir(app_dir)

    def _stage_update(self, bg, progress_cb=None):
        """Worker thread: install the downloaded update beside the running
        app.  Returns ``(staged, None)`` or ``(None, reason)``.
        *progress_cb* is told how far the Windows install is, 0-100."""
        if bg["how"] == "windows":
            app_dir = update_slots.installed_app_dir()
            if bg.get("stage_dir") != update_slots.next_dir(app_dir):
                # an unelevated run (PAD-1646): the setup exe cannot be run
                # into a folder from here, so the download is all there is
                # and Restart to update runs it
                return None, None
            if update_slots.staged_install_ok(app_dir, bg["version"]):
                return update_slots.next_dir(app_dir), None
            ok, info = update_slots.stage_install(
                bg["path"], app_dir, bg["version"],
                cancel_cb=bg["cancel"].is_set, progress_cb=progress_cb)
            return (update_slots.next_dir(app_dir), None) if ok \
                else (None, info)
        ok, info = stage_update_macos(bg["path"])
        return (info, None) if ok else (None, info)

    def _stage_update_from_changes(self, bg, post):
        """Worker thread (PAD-1519): get *bg*'s version ready from the files
        already installed plus the ones the release changed, with no setup
        exe.  Returns ``(staged folder, what it took)`` or ``(None, why
        not)``; the caller then downloads the installer as before.

        The banner says Downloading while the folder is filled (the copy of
        the unchanged files is a few seconds; the bar is the changed files
        coming down) and Installing for the compile and the rest."""
        from .core import update_delta
        version, installer = bg["version"], bg["installer"]
        app_dir = update_slots.installed_app_dir()
        if not app_dir:
            return None, "this copy was not installed by the setup program"
        if update_slots.swap_failed_version() == version:
            # before the look for a staged copy: the one that would not
            # swap in is still there, and without the setup exe on disk it
            # would fail the same way again
            return None, "switching to it in place did not work last time"
        stage_dir = bg.get("stage_dir") or update_slots.next_dir(app_dir)
        if update_slots.staged_install_ok(app_dir, version, staged=stage_dir):
            return stage_dir, "it was ready already"
        cancel = bg["cancel"].is_set
        took = {}
        started = time.time()
        lst = os.path.join(stage_dir, ".pad_compile.lst")

        def _fill(target, _copy_progress):
            manifest = update_delta.fetch_manifest(installer["delta"],
                                                   version)
            last = [-5]

            def _progress(stage, done, total):
                if stage != "download" or not total:
                    return
                pct = min(100, int(done * 100 / total))
                if pct >= last[0] + 5:     # the banner redraws every 5 %
                    last[0] = pct
                    post(self._background_update_progress, bg, pct)
            took.update(update_delta.build_tree(
                manifest, app_dir, target, cancel_cb=cancel,
                progress_cb=_progress,
                max_download=int(installer.get("size") or 0) or None))
            post(self._background_update_installing, bg)
            return update_delta.compile_args(target, took["changed"], lst)

        def _installed(pct):
            # dropped by _background_update_progress until the banner is
            # on Installing
            post(self._background_update_progress, bg, pct, "installing")
        try:
            ok, info = update_slots.stage_delta_install(
                _fill, app_dir, version, cancel_cb=cancel,
                progress_cb=_installed, target=stage_dir)
        except InterruptedError:
            raise
        except update_delta.DeltaUnavailable as e:
            return None, str(e)
        except Exception as e:                              # noqa: BLE001
            return None, f"{type(e).__name__}: {e}"
        if not ok:
            return None, info
        try:
            os.unlink(lst)
        except OSError:
            pass

        def _mb(n):
            return ("%.1f MB" if n < 10e6 else "%.0f MB") % (n / 1e6)
        whole = int(installer.get("size") or 0)
        note = "%d changed file%s, %s downloaded%s, ready in %.0f s" % (
            took["fetched"], "" if took["fetched"] == 1 else "s",
            _mb(took["fetched_bytes"]),
            " instead of the %s installer" % _mb(whole) if whole else "",
            time.time() - started)
        return stage_dir, note

    def _make_update_from_changes(self, bg, post):
        """Worker thread (PAD-2652): make *bg*'s version from the copy that
        is running plus the parts that changed.  Linux: the new AppImage,
        where the whole download would have put it.  Mac: the new app beside
        this one, ready for the swap.  Returns ``(True, staged app or None,
        what it took)`` or ``(False, None, why not)``; the caller then
        downloads it whole."""
        from . import __version__
        from .core import update_delta_bundle as udb
        from .core import updater
        version, installer = bg["version"], bg["installer"]
        cancel = bg["cancel"].is_set
        whole = int(installer.get("size") or 0)
        started = time.time()
        last = [-5]

        def _progress(done, total):
            pct = min(100, int(done * 100 / total)) if total else 0
            if pct >= last[0] + 5:         # the banner redraws every 5 %
                last[0] = pct
                post(self._background_update_progress, bg, pct)
        try:
            if installer["kind"] == "appimage":
                current = os.environ.get("APPIMAGE")
                if not current:
                    return False, None, "this copy is not an AppImage"
                new, old, lists = udb.fetch_lists(
                    installer, version, __version__, udb.APPIMAGE)
                staged = None
                took = udb.build_appimage(
                    new, old, current, installer["url"], bg["path"],
                    sha256=installer.get("sha256"), cancel_cb=cancel,
                    progress_cb=_progress)
            else:
                bundle = updater.macos_app_bundle()
                if not bundle:
                    return False, None, "this copy is not an installed app"
                parent = os.path.dirname(bundle)
                if not os.access(parent, os.W_OK):
                    return False, None, "%s is not writable by you" % parent
                new, old, lists = udb.fetch_lists(
                    installer, version, __version__, udb.APP)
                staged = updater.macos_staged_path(bundle)
                took = udb.build_app(new, old, bundle, staged,
                                     whole_size=whole, cancel_cb=cancel,
                                     progress_cb=_progress)
                err = updater.macos_signature_error(staged, bundle)
                if err:
                    shutil.rmtree(staged, ignore_errors=True)
                    return False, None, "its signature is not valid: " + err
        except InterruptedError:
            raise
        except udb.DeltaUnavailable as e:
            return False, None, str(e)
        except Exception as e:                              # noqa: BLE001
            return False, None, f"{type(e).__name__}: {e}"
        note = "%.1f MB fetched%s, ready in %.0f s" % (
            (took["fetched_bytes"] + lists) / 1e6,
            " instead of %.0f MB" % (whole / 1e6) if whole else "",
            time.time() - started)
        return True, staged, note

    def _background_update_downloading(self, bg, why):
        """The changed-files route gave up (PAD-1519), possibly after its
        banner had moved on to Installing: say why, and show the installer's
        download."""
        if getattr(self, "_bg_update", None) is not bg:
            return
        bg["stage"], bg["pct"] = "downloading", None
        what = ("its installer" if bg["how"] == "windows"
                else "the whole app")
        self.window.append_log(
            f"v{bg['version']} can't be made from the changed files alone "
            f"({why}) - downloading {what} instead.", "info")
        self._show_background_update(bg)

    def _background_update_installing(self, bg):
        if getattr(self, "_bg_update", None) is not bg:
            return
        bg["stage"], bg["pct"] = "installing", None
        self.window.append_log(
            f"Installing v{bg['version']} in the background...", "info")
        self._show_background_update(bg)

    def _background_update_ready(self, bg, reused=False, staged=None,
                                 err=None, note=None):
        if getattr(self, "_bg_update", None) is not bg:
            return
        bg["stage"], bg["pct"], bg["staged"] = "ready", None, staged
        if err:
            self.window.append_log(
                f"Couldn't install v{bg['version']} in the background "
                f"({err}). Restart to update will run its installer instead.",
                "warning")
        self.window.append_log(
            f"Update v{bg['version']} is "
            + ("installed" if staged
               else "already downloaded" if reused else "downloaded")
            + (f" ({note})" if note else "")
            + (" - restarting into it." if getattr(
                self, "_restart_pending", None)
               else " - press Restart to update whenever you're ready."),
            "success")
        self._show_background_update(bg)
        if getattr(self, "_restart_pending", None):
            # the user already asked to restart: look once more for an even
            # newer release, then go
            self._recheck_then_restart(bg)

    def _background_update_failed(self, bg, err):
        """Fall back to the update waiting for Install update, which
        downloads it again with the progress window."""
        if getattr(self, "_bg_update", None) is not bg:
            return
        self._bg_update = None
        self._restart_pending = None       # nothing to restart into by itself
        self.window.append_log(
            f"Couldn't download v{bg['version']} in the background ({err}). "
            "Press Install update to try again.", "warning")
        self.window.show_update_banner(bg["version"], bg["url"],
                                       installer=bg["installer"])

    def _on_update_auto_download_change(self, on):
        """Persist ⚙ Updates > Download updates in the background and act on
        it now: on starts fetching an update already on offer, off stops one
        mid-download (a finished one stays ready - it costs nothing more)."""
        self._settings[AUTO_DOWNLOAD_KEY] = bool(on)
        self._save_settings()
        self.window.append_log(
            "Download and install updates in the background: %s."
            % ("on" if on else "off"), "info")
        offer = getattr(self, "_update_offer", None)
        bg = getattr(self, "_bg_update", None)
        if not on and bg and bg["stage"] in ("downloading", "installing"):
            bg["cancel"].set()
            self._bg_update = None
            self._restart_pending = None
            self.window.show_update_banner(bg["version"], bg["url"],
                                           installer=bg["installer"])
        elif on and offer and not bg and offer[2] is not None:
            self._start_background_update(*offer)

    def _install_staged_update(self, version):
        """Restart to update: the update is ready, so - once the release feed
        says nothing newer has come out - go straight to it, no download
        window.  Returns False when there is nothing staged for *version* to
        use."""
        bg = getattr(self, "_bg_update", None)
        if not bg or bg["version"] != version:
            return False
        if bg["stage"] in ("downloading", "installing"):
            self.window.append_log(
                f"v{version} is still {bg['stage']} - Restart to update "
                "appears when it's done.", "info")
            return True
        self._recheck_then_restart(bg)
        return True

    # How long Restart to update waits for a newer release whose installers
    # are still uploading before it settles for the one it has (seconds), and
    # how often it looks again meanwhile.
    PUBLISHING_WAIT_S = 600
    PUBLISHING_POLL_MS = 30000
    # How long the release feed's last answer stands for (seconds): a
    # Restart to update inside it goes straight to the restart.
    RECHECK_FRESH_S = 60

    def _recheck_then_restart(self, bg):
        """Restart to update, step one: is the ready version still the newest?

        David: "if I deploy multiple updates, and the user has the app open
        while they are releasing, what happens when they restart? they should
        get the LATEST one, not have to restart multiple times."  The ready
        update is whatever the last automatic check found, and that check
        runs every few hours, so a window left open across two releases had
        the older one ready - restarting into it only for that version's own
        startup check to find the newer one and ask for a second restart.

        So the click asks the release feed first (one request, capped at
        a few seconds, off the loop).  Something newer is fetched and
        installed in the background instead, and the app restarts into it by
        itself when it is ready (re-checking again then, so a third release
        is caught the same way).  A newer release whose installers are still
        uploading is waited for, up to :attr:`PUBLISHING_WAIT_S`.  No answer
        (offline) restarts into what is ready - never a reason to refuse it.
        """
        if bg.get("rechecking"):
            return
        # PAD-1646: the feed said this version was the newest a moment ago
        # (the check that found it, or the last one to confirm it) - asking
        # again is a second or more of every Restart spent on the network
        # for an answer already in hand
        asked = getattr(self, "_update_offer_at", None)
        if (asked is not None and bg["stage"] == "ready"
                and time.monotonic() - asked < self.RECHECK_FRESH_S
                and not (getattr(self, "_restart_pending", None)
                         or {}).get("publishing")):
            self._restart_pending = None
            self._restart_into(bg)
            return
        bg["rechecking"] = True
        mfr_repo = (self._current_mfr.update_repo
                    if self._current_mfr else None)
        self.window.append_log(
            "Checking whether v%s is still the newest release before "
            "restarting..." % bg["version"], "info")

        def _run():
            publishing = []
            try:
                fresh = check_for_update(__version__, repo=mfr_repo,
                                         not_ready_cb=publishing.append)
                failed = None
            except Exception as e:                      # noqa: BLE001
                fresh, failed = None, f"{type(e).__name__}: {e}"
            try:
                self.root.after(0, self._after_restart_recheck, bg, fresh,
                                failed, publishing[0] if publishing else None)
            except RuntimeError:
                pass                       # window gone
        threading.Thread(target=_run, daemon=True,
                         name="update-recheck").start()

    def _after_restart_recheck(self, bg, fresh, failed, publishing):
        bg["rechecking"] = False
        if not failed:
            self._update_offer_at = time.monotonic()    # the feed answered
        if getattr(self, "_bg_update", None) is not bg:
            return                         # replaced or switched off meanwhile
        from .core.updater import _parse_version
        have = _parse_version(bg["version"])
        if (fresh and fresh[3] is not None
                and _parse_version(fresh[0]) > have):
            newest, url, _notes, installer = fresh
            self.window.append_log(
                f"v{newest} has been released since v{bg['version']} was got "
                f"ready - getting v{newest} instead. PAD restarts into it by "
                "itself as soon as it's ready.", "info")
            self._restart_pending = {"version": newest, "publishing": False}
            bg["cancel"].set()
            self._bg_update = None
            self._update_offer = (newest, url, installer)
            self._start_background_update(newest, url, installer)
            return
        if publishing and _parse_version(publishing) > have:
            since = bg.setdefault("waiting_since", time.time())
            if time.time() - since < self.PUBLISHING_WAIT_S:
                if not (getattr(self, "_restart_pending", None) or {}).get("publishing"):
                    self.window.append_log(
                        f"v{publishing} is being published right now - PAD "
                        "restarts into it as soon as its download is up.",
                        "info")
                self._restart_pending = {"version": publishing,
                                         "publishing": True}
                self._show_background_update(bg)
                try:
                    self.root.after(self.PUBLISHING_POLL_MS,
                                    self._publishing_poll, bg)
                except RuntimeError:
                    pass
                return
            self.window.append_log(
                f"v{publishing} is still being published after "
                f"{self.PUBLISHING_WAIT_S // 60} minutes - restarting into "
                f"v{bg['version']} now.", "warning")
        if failed:
            self.window.append_log(
                f"Couldn't check for a newer release ({failed}) - restarting "
                f"into v{bg['version']}.", "warning")
        self._restart_pending = None
        self._restart_into(bg)

    def _publishing_poll(self, bg):
        """The wait for a release still being published: look again, unless
        the user said Don't restart (or restarted) meanwhile."""
        if (getattr(self, "_bg_update", None) is bg
                and (getattr(self, "_restart_pending", None) or {}).get("publishing")):
            self._recheck_then_restart(bg)

    def _cancel_pending_restart(self):
        """Banner: Don't restart.  The update carries on getting ready and
        waits for Restart to update like any other."""
        if not getattr(self, "_restart_pending", None):
            return
        self._restart_pending = None
        self.window.append_log("Restart canceled - the update will wait for "
                               "Restart to update.", "info")
        bg = getattr(self, "_bg_update", None)
        if bg:
            bg.pop("waiting_since", None)
            self._show_background_update(bg)

    def _restart_with_ready_now(self):
        """Banner, while a newer release is being published: Restart with
        the ready version now rather than wait for it."""
        bg = getattr(self, "_bg_update", None)
        if not bg or bg["stage"] != "ready":
            return
        self._restart_pending = None
        self._restart_into(bg)

    def _restart_into(self, bg):
        """Restart to update, step two: switch to *bg*'s version - the
        staged swap, else its downloaded installer."""
        version = bg["version"]
        if not self._other_windows_closed(version):
            return
        if bg.get("staged") and self._swap_in_staged(bg):
            return True
        if not staged_update_ok(bg["path"], bg["installer"],
                                check_digest=False):
            # gone from under us (a temp-folder cleaner): the Install update
            # route downloads it again
            self._bg_update = None
            self._install_update(version, bg["installer"])
            return
        self.window.append_log(f"Restarting to update to v{version}...",
                               "info")
        self._update_downloaded(_NO_DIALOG, bg["path"], version,
                                bg["installer"].get("kind"), ask=False)

    def _other_windows_closed(self, version):
        """PAD-2623: a second PAD window keeps the app's files in use, so
        the update cannot replace them.  Ask for it to be closed before
        anything is touched.  False: the user chose not to update now."""
        app_dir = update_slots.installed_app_dir()
        while True:
            titles = update_slots.other_windows(app_dir)
            if not titles:
                return True
            if not messagebox.askretrycancel(
                    "Close the other PAD window",
                    "PAD can't update while another PAD window is open.\n\n"
                    "Save your work there and close it, then press Retry."
                    "\n\n" + "\n".join(titles)):
                self.window.append_log(
                    f"v{version} was not installed: another PAD window is "
                    "open. Close it, then start the update again.",
                    "warning")
                return False

    def _swap_in_staged(self, bg):
        """Restart to update with the new version already installed beside
        this one: hand the swap to its helper and close.  False (nothing
        done) when the staged copy is not usable any more, so the caller
        runs the installer instead."""
        version = bg["version"]
        if getattr(self, "_swap_started", False):
            # PAD-1034: a second click while the app closes must not start a
            # second helper - two renaming the same folders lost the install
            self._close_for_update()
            return True
        if bg["how"] == "windows":
            app_dir = update_slots.installed_app_dir()
            stage_dir = bg.get("stage_dir") or (
                update_slots.next_dir(app_dir) if app_dir else None)
            if not app_dir or not update_slots.staged_install_ok(
                    app_dir, version, staged=stage_dir):
                return False
            # PAD-1646: got ready in the user's own folder by a run without
            # Administrator - the swap is started elevated (Windows asks
            # once) and takes it from there
            from_user = stage_dir != update_slots.next_dir(app_dir)
            if update_slots.swap_failed_version() == version:
                # PAD-1529: the helper could not switch to this version a
                # moment ago and brought this one back up to fetch the
                # installer.  Trying the same swap again cost another close,
                # another wait and another failure before the installer ran
                self.window.append_log(
                    f"Switching to v{version} in place did not work last "
                    "time - running its installer.", "info")
                return False
            # the helper only renames once this process is gone, so the
            # state is written first, as for the installer (PAD-188)
            self._save_session_state()
            if from_user:
                ok, info = update_slots.start_swap(
                    app_dir, version, bg["path"], staged=stage_dir,
                    elevate=True)
                if not ok and info == update_slots.NOT_ALLOWED:
                    # No at the prompt: nothing was started and nothing
                    # changed.  Not the setup program's turn - it would
                    # only ask the same question again
                    self.window.append_log(
                        f"v{version} was not switched to: Windows asked for "
                        "Administrator permission and it was not given. "
                        "Press Restart to update again whenever you're "
                        "ready.", "warning")
                    return True
            else:
                ok, info = update_slots.start_swap(app_dir, version,
                                                   bg["path"])
        else:
            self._save_session_state()
            ok, info = commit_update_macos(bg["staged"])
        if not ok:
            self.window.append_log(
                f"Couldn't switch to v{version} in place ({info}) - running "
                "its installer instead.", "warning")
            return False
        self._swap_started = True
        self.window.append_log(
            f"Restarting into v{version} - the app will close and reopen "
            "updated.", "info")
        self._restart_wsl_on_close = True
        self._show_update_splash(version)
        self._close_for_update()
        return True

    def _show_update_splash(self, version):
        """PAD-1036: the window the user watches from the Restart click to
        the new version's window (core/update_splash), opened BEFORE the
        app closes down - the emulator and WSL shutdowns in _on_close are
        the first part of the wait.  Best effort: the restart never waits
        on it."""
        tr = None
        ctx = getattr(self, "ctx", None)
        try:
            tr = translator(ctx.store.get("shell", "lang"))
        except Exception:                                   # noqa: BLE001
            pass
        # PAD-2751: it grows out of this window, so the eye follows the
        # app into the small card (None when minimised: it fades in)
        ok, info = update_splash.start_splash(
            version, tr=tr, from_rect=update_splash.window_rect())
        if not ok:
            log.debug("no update splash: %s", info)

    def _install_update(self, version, installer):
        """Banner/gear "Install update" / "Download update" click.

        Windows downloads the release's setup exe and runs it silently.
        The app download carries no Mark-of-the-Web, so SmartScreen never
        fires (a browser download of the same unsigned exe re-runs the
        "Windows protected your PC" gauntlet on every release).  The app
        starts unelevated (PAD-1563), so the setup exe's one UAC prompt is
        the only question asked.  The installer's /RELAUNCH=1 hook reopens the app
        when the silent install-over-the-top finishes (jim-beam: "is
        there a smarter way" than the per-update security pass).

        Linux downloads the AppImage and offers to start it — same
        download machinery, different ending, because an AppImage isn't
        installed anywhere.  See core/updater._pick_installer_asset for
        why Linux stopped going through a browser at all.

        With the update already downloaded in the background (PAD-1024) the
        click is Restart to update and skips all of that.
        """
        if self._install_staged_update(version):
            return
        version, installer = self._freshest_update(version, installer)
        if installer is None:
            return
        dest = os.path.join(self._update_download_dir(installer),
                            installer["name"])
        cancel = threading.Event()
        dialog = self.window.open_update_download_dialog(version, cancel.set)
        total = int(installer.get("size") or 0)

        def _progress(done):
            self.root.after(0, dialog.set_progress, done, total)

        def _run():
            try:
                download_installer(
                    installer["url"], dest,
                    expected_sha256=installer.get("sha256"),
                    expected_size=installer.get("size"),
                    progress_cb=_progress, cancel_cb=cancel.is_set)
            except InterruptedError:
                self.root.after(0, dialog.close)  # user cancelled — quiet
                return
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                self.root.after(0, self._install_update_failed, dialog, err)
                return
            self.root.after(
                0, self._update_downloaded, dialog, dest, version,
                installer.get("kind"))
        threading.Thread(target=_run, daemon=True).start()

    def _update_download_dir(self, installer):
        """Where the downloaded update should land.

        The Windows setup exe is a throwaway — it installs itself over
        the top and the file is never wanted again, so temp is right.
        The AppImage is the opposite: it *is* the new app, so it has to
        land somewhere the user will find it and can keep.  Next to the
        AppImage they're running now is the best of those (that's where
        they chose to keep it, and the new one lands beside the old);
        ~/Downloads and then $HOME are the fallbacks for the read-only
        cases — /opt, /usr/local, a mounted image.

        A candidate that would write *over the AppImage we are running
        from* is skipped: normally impossible (the download is a
        different version, so a different filename), but a user who
        renamed theirs to the incoming name would otherwise have the
        running app truncated under it — too cheap a check to skip for
        how bad that is.
        """
        import tempfile
        if (installer.get("kind") or "") != "appimage":
            return tempfile.gettempdir()
        current = os.environ.get("APPIMAGE")   # set by the AppImage runtime
        candidates = []
        if current:
            candidates.append(os.path.dirname(os.path.abspath(current)))
        home = os.path.expanduser("~")
        candidates.append(os.path.join(home, "Downloads"))
        candidates.append(home)
        for d in candidates:
            if not d or not os.path.isdir(d) or not os.access(d, os.W_OK):
                continue
            if current and (os.path.abspath(os.path.join(d, installer["name"]))
                            == os.path.abspath(current)):
                continue
            return d
        return tempfile.gettempdir()

    def _update_downloaded(self, dialog, path, version, kind, ask=True):
        """Main-thread continuation once the update file is on disk.
        ``ask=False`` is Restart to update: the click was the yes."""
        if kind == "appimage":
            self._finish_appimage_update(dialog, path, version, ask=ask)
        elif kind == "macos-dmg":
            self._finish_macos_update(dialog, path, version)
        else:
            self._launch_downloaded_installer(dialog, path, version)

    def _finish_macos_update(self, dialog, path, version):
        """macOS: swap the bundle and relaunch, with no Gatekeeper prompt.

        THE POINT IS THE PROMPT THAT DOESN'T APPEAR.  Downloading the .dmg in
        a browser marks it with ``com.apple.quarantine``, and the app is not
        notarised, so every single release cost the user the same routine:
        open the image, drag to Applications, double-click, be told it "can't
        be opened because Apple cannot check it for malicious software", go to
        System Settings, Privacy & Security, Open Anyway, and type a password.
        Nothing about that is a security decision the user is making — they
        already trust the app, they are running it.  The flag is set by the
        DOWNLOADER, so fetching the image ourselves means it is never set.

        Falls back to the browser when the bundle can't be replaced in place,
        which is the one case that genuinely needs a password.
        """
        dialog.close()
        ok, err = install_update_macos(path)
        if not ok:
            self.window.append_log(
                f"Downloaded v{version}, but couldn't install it over the "
                f"running app — {err}.", "warning")
            messagebox.showinfo(
                "Finish the update by hand",
                f"v{version} downloaded to:\n\n{path}\n\n"
                f"It couldn't be installed automatically ({err}), so open the "
                "disk image and drag the app into Applications as usual.")
            desktop.open_path(os.path.dirname(path))
            return
        self.window.append_log(
            f"Installing v{version} and restarting…", "success")
        self._close_for_update()

    def _finish_appimage_update(self, dialog, path, version, ask=True):
        """Linux: the download IS the new app — make it runnable and offer
        to start it.

        Deliberately not an install: nothing is overwritten and the old
        AppImage stays exactly where it is, so a bad update costs the
        user a delete rather than a working copy of the app.  The chmod
        is the part that can't be skipped — an AppImage without the
        execute bit is a file that does nothing when double-clicked,
        which is the very complaint this whole change answers.
        """
        dialog.close()
        try:
            os.chmod(path, 0o755)
        except OSError as e:
            self.window.append_log(
                f"Downloaded v{version}, but couldn't mark it executable "
                f"({e}) — run `chmod +x` on it before starting it.", "warning")
        self.window.append_log(f"Update v{version} downloaded to {path}.",
                               "success")
        # PAD-937: with ⚙ Updates > Old versions set, the new one clears the
        # old ones away when it starts, so don't hand the user the chore
        from .core.old_versions import normalize_old_versions
        if normalize_old_versions(self._settings.get("old_versions_keep")) < 0:
            old_note = ("The version you're running now is untouched — "
                        "delete its AppImage whenever you're happy with the "
                        "new one, or pick Settings > Updates > Old versions "
                        "to have PAD do it.")
        else:
            old_note = ("The version you're running now is untouched; the "
                        "new one clears old versions away when it starts "
                        "(Settings > Updates > Old versions).")
        if not ask:
            self.window.append_log(old_note, "info")
        elif not messagebox.askyesno(
                "Update downloaded",
                f"Version {version} has been saved to:\n\n{path}\n\n"
                "Start it now?  This window will close.\n\n" + old_note,
                default="yes"):
            return
        # BEFORE THE SUCCESSOR IS STARTED, not on the way out behind it: the
        # new AppImage reads settings.json the moment it opens, and this
        # process is still taking the emulators down at that point (PAD-188).
        self._save_session_state()
        ok, err = desktop.run_detached([path])
        if not ok:
            self.window.append_log(
                f"Couldn't start the downloaded AppImage — {err}.", "error")
            messagebox.showerror(
                "Couldn't start the new version",
                f"v{version} downloaded fine, but wouldn't start:\n\n"
                f"{err}\n\nRun it yourself from:\n{path}")
            return
        self.window.append_log(f"Started v{version} — closing this window.",
                               "info")
        self._close_for_update()

    def _freshest_update(self, version, installer):
        """``(version, installer)`` to actually install, re-checked now.

        The banner is filled in by ONE check, 1.5 s after launch, and then
        stands until the app is restarted — so a window left open across a
        release offers whatever was latest when it opened.  A tester pressed
        Install on a laptop showing 0.81 and got 0.81, days after it stopped
        being the newest, and asked for exactly this: notice, and let him
        choose.

        A failed re-check is not a reason to block an install that was already
        on offer — say so and go ahead with what the banner had.  Returns
        ``(version, None)`` when the user declines, which cancels the install.
        """
        mfr_repo = (self._current_mfr.update_repo
                    if self._current_mfr else None)
        # One 5-second-capped request on the click that is about to start a
        # download anyway; log the reason first so the pause is explained.
        self.window.append_log(
            "Checking whether %s is still the newest release..." % version,
            "info")
        try:
            fresh = check_for_update(__version__, repo=mfr_repo)
        except Exception as e:
            self.window.append_log(
                "Couldn't re-check for a newer release before installing "
                "(%s) — installing %s, the version this window was offered."
                % (e, version), "warning")
            return version, installer
        if not fresh:
            return version, installer
        newest, _url, _notes, newest_installer = fresh
        if newest == version or newest_installer is None:
            return version, installer
        self.window.append_log(
            "Version %s has been published since this window last checked "
            "(it was offering %s)." % (newest, version), "info")
        if not messagebox.askyesno(
                "A newer version is available",
                "This window was offering version %s, but %s has been "
                "released since it last checked.\n\nInstall %s instead?"
                % (version, newest, newest),
                default="yes"):
            # Declining means "not that one" — installing the stale build over
            # the top would be the one thing he did not ask for.
            self.window.append_log(
                "Update canceled — %s was left in place." % __version__,
                "info")
            return version, None
        return newest, newest_installer

    def _install_update_failed(self, dialog, err):
        """Main-thread continuation when the installer download fails."""
        dialog.close()
        self.window.append_log(f"Update download failed — {err}.", "error")
        messagebox.showerror(
            "Update failed",
            "Couldn't download the update installer.\n\n"
            f"Details: {err}\n\n"
            "You can still update manually via the banner's "
            "Release notes button (opens the GitHub release page).")

    def _launch_downloaded_installer(self, dialog, path, version):
        """Main-thread continuation: hand off to the silent installer.

        On a successful launch the app must get out of the way
        immediately — the installer overwrites {app}\\python while we're
        running from it (its /FORCECLOSEAPPLICATIONS makes any straggler
        harmless, but exiting cleanly here saves settings first).

        "SAVES SETTINGS FIRST" IS WRITTEN DOWN HERE NOW RATHER THAN HOPED FOR
        (PAD-188).  The straggler being harmless is about the app's FILES; the
        session's state is a different question, and it was answered by a race
        - _on_close saved after a bounded-but-slow emulator shutdown, and the
        installer force-closes this process as soon as the copy starts.  The
        save happens before the installer exists at all.
        """
        dialog.close()
        # /FORCECLOSEAPPLICATIONS would end another PAD window unsaved
        if not self._other_windows_closed(version):
            return
        self._save_session_state()
        try:
            ok = launch_installer_windows(path)
        except Exception:
            ok = False
        if not ok:
            self.window.append_log(
                "Couldn't start the update installer.", "error")
            messagebox.showerror(
                "Update failed",
                "The update downloaded but its installer couldn't be "
                "started.\n\nYou can run it yourself from:\n" + str(path))
            return
        self.window.append_log(
            f"Installing v{version} — the app will close and reopen "
            f"updated.", "info")
        self._restart_wsl_on_close = True
        self._show_update_splash(version)
        self._close_for_update()

    def _quit_key_server_for_update(self):
        """Quit-time half of PAD-1961: the Key Server outlives the app, so
        an update would leave it running the old version from the renamed
        old folder.  Quit it and note how it ran; the updated app starts it
        again (keyserver.core.restart_after_update).  Best effort."""
        if sys.platform != "win32":
            return
        try:
            from .keyserver import core as keyserver
            line = keyserver.quit_for_update()
        except Exception:                                   # noqa: BLE001
            return
        if line:
            self.window.append_log(line, "info")

    def _restart_wsl_for_update(self):
        """Quit-time half of an in-app update: shut WSL down so the updated
        app starts a fresh VM.  See core/updater.restart_wsl_for_update for
        why, and for what it will not shut down.  Best effort - nothing here
        may stop the app closing for its installer."""
        try:
            line = restart_wsl_for_update()
        except Exception:                                   # noqa: BLE001
            return
        if line:
            self.window.append_log(line, "info")

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _preview_codes(self):
        """The preview codes settings.json holds (core/preview.py)."""
        from .core import preview
        got = self._settings.get(preview.SETTINGS_KEY)
        return [c for c in got if isinstance(c, str)] if isinstance(got, list) else []

    def _load_preview_codes(self):
        """Check the stored preview codes ONCE for this run and cache the answer
        (core/preview.py): every gated place asks ``preview.enabled``.  The
        check is pure-Python Ed25519, a few milliseconds a code; the time it
        took goes in the log with what it turned on."""
        from .core import preview
        codes = self._preview_codes()
        # PAD-1548: a code for features every copy has now is dropped, not
        # reported at every start (the window that removed codes went with
        # the last preview)
        kept = preview.without_spent(codes)
        if len(kept) != len(codes):
            if kept:
                self._settings[preview.SETTINGS_KEY] = kept
            else:
                self._settings.pop(preview.SETTINGS_KEY, None)
            if not self._capture_run():
                try:
                    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
                    write_json_atomic(SETTINGS_FILE, self._settings)
                except OSError:
                    pass        # dropped again at the next start
        rows = preview.load(kept)
        self._preview_startup = (rows, preview.load_ms())

    def _log_preview_startup(self):
        """One log line per stored preview code, and what the start-up check
        cost; nothing at all for a copy with no codes (nearly everyone)."""
        rows, ms = getattr(self, "_preview_startup", ([], 0.0))
        for st in rows:
            for line in st.lines:
                self.window.append_log(
                    "Preview features: %s." % line,
                    "info" if st.active else "warning")
        if rows:
            self.window.append_log(
                "Preview features: %d code(s) checked in %.0f ms."
                % (len(rows), ms), "info")

    def _on_preview_codes_change(self, codes):
        """The Preview features dialog changed the stored codes: save them."""
        from .core import preview
        if codes:
            self._settings[preview.SETTINGS_KEY] = list(codes)
        else:
            self._settings.pop(preview.SETTINGS_KEY, None)
        try:
            self._save_settings()
        except Exception:
            pass

    def _load_settings_file(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        return {}

    def _window_is_maximized(self):
        """True when the desktop host's window is maximized right now."""
        host = self.ctx.host
        return bool(host and host.is_maximized())

    def saved_geometry(self):
        """(width, height, x, y, maximized) from settings.json ("WxH+X+Y"),
        for the desktop host to open the window where it was left; None
        when nothing usable is saved."""
        return geometry_from_settings(self._settings)

    def _on_language_change(self, code):
        """The app's language (gear menu > Language, PAD-458), kept in
        settings."""
        self._settings["ui_language"] = code
        self._save_settings()

    def _on_ui_zoom_change(self, zoom):
        """The page's zoom (Ctrl +/-), kept in settings."""
        try:
            zoom = float(zoom)
        except (TypeError, ValueError):
            return
        zoom = max(0.6, min(2.0, zoom))
        self._settings["ui_zoom"] = zoom
        self.ctx.store.set("shell", zoom=zoom)
        self._save_settings()

    def _save_settings(self):
        if self._capture_run():
            return
        if App._queue_driving(self):
            # the fields on screen are the queue's: keep the user's, as they were when it started
            try:
                os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
                write_json_atomic(SETTINGS_FILE, self._settings)
            except OSError:
                pass
            return
        if self._current_mfr is not None:
            self._save_manufacturer_paths(self._current_mfr.key)
            self._settings["last_manufacturer"] = self._current_mfr.key
        self._settings["theme"] = self.window._current_theme
        # Per-picker-type last-used folders (audio/video/image replacements,
        # mod packs) survive restarts.
        dirs = getattr(self.window, "_last_browse_dirs", None)
        if dirs:
            self._settings["browse_dirs"] = dirs
        # The Emulate tab's card, globally — the last one used, whatever project
        # was open.  The per-project copy in the anchor is the authority and is
        # written by _on_close / _materialize_anchor; this is the fallback for
        # having no project, which the anchor save cannot cover because it is
        # skipped outright when the folder has no anchor.  Read defensively:
        # _save_settings also runs on the way out, and a var read after the
        # window has gone raises rather than returning "".
        card_var = getattr(self.window, "emulate_card_var", None)
        if card_var is not None:
            try:
                self._settings["emulate_card"] = card_var.get().strip()
            except Exception:
                pass
        # The JJP emulator's game ISO rides the same rail but under its OWN
        # key: a Stern .raw card and a JJP .iso in one setting is a bug waiting
        # for the first manufacturer switch.
        jjp_iso_var = getattr(self.window, "jjp_emulate_iso_var", None)
        if jjp_iso_var is not None:
            try:
                self._settings["jjp_emulate_iso"] = jjp_iso_var.get().strip()
            except Exception:
                pass
        # The Spike 1 card image, its own key (see the restore side).
        s1_var = getattr(self.window, "spike1_emulate_card_var", None)
        if s1_var is not None:
            try:
                self._settings["spike1_emulate_card"] = s1_var.get().strip()
            except Exception:
                pass
        # The BoF emulator's .fun, its own key likewise (PAD-257).
        bof_var = getattr(self.window, "bof_emulate_fun_var", None)
        if bof_var is not None:
            try:
                self._settings["bof_emulate_fun"] = bof_var.get().strip()
            except Exception:
                pass
        # The Spooky emulator's update file, likewise (PAD-266).
        spk_var = getattr(self.window, "spooky_emulate_file_var", None)
        if spk_var is not None:
            try:
                self._settings["spooky_emulate_file"] = spk_var.get().strip()
            except Exception:
                pass
        # The Pinball Brothers emulator's update file, likewise (PAD-271).
        pb_var = getattr(self.window, "pb_emulate_file_var", None)
        if pb_var is not None:
            try:
                self._settings["pb_emulate_file"] = pb_var.get().strip()
            except Exception:
                pass
        # The Chicago Gaming emulator's image, likewise (PAD-2382).
        cgc_var = getattr(self.window, "cgc_emulate_file_var", None)
        if cgc_var is not None:
            try:
                self._settings["cgc_emulate_file"] = cgc_var.get().strip()
            except Exception:
                pass
        # The Stern SAM emulator's code file, likewise (PAD-2512).
        sam_var = getattr(self.window, "sam_emulate_file_var", None)
        if sam_var is not None:
            try:
                self._settings["sam_emulate_file"] = sam_var.get().strip()
            except Exception:
                pass
        # The Pedretti Gaming emulator's update, likewise (PAD-2510).
        ped_var = getattr(self.window, "pedretti_emulate_file_var", None)
        if ped_var is not None:
            try:
                self._settings["pedretti_emulate_file"] = ped_var.get().strip()
            except Exception:
                pass
        # The Pinball 2000 emulator's chips, likewise (PAD-2571).
        p2k_var = getattr(self.window, "pinball2000_emulate_file_var", None)
        if p2k_var is not None:
            try:
                self._settings["pinball2000_emulate_file"] = p2k_var.get().strip()
            except Exception:
                pass
        # Every per-project field, globally: the fallback for having no
        # project, and the first launch's migration (apply_project_fields).
        try:
            self._settings["project_fields"] = App.project_fields_state(self)
        except Exception:
            pass
        # The Multi-boot tab's form, globally — the fallback for having no
        # project, which the anchor save cannot cover.  multiboot_state()
        # swallows a failed read, the way the try/except above each of these
        # does.
        multi = self.multiboot_state()
        if multi:
            self._settings["multiboot_state"] = multi
        states_var = getattr(self.window, "emulate_savestates_var", None)
        if states_var is not None:
            try:
                self._settings["emulate_savestates"] = bool(states_var.get())
            except Exception:
                pass
        ovr_var = getattr(self.window, "emulate_overrides_var", None)
        if ovr_var is not None:
            try:
                self._settings["emulate_overrides"] = bool(ovr_var.get())
            except Exception:
                pass
        # PAD-149: the Emulate tab's machine row, globally and only globally
        # (see _restore_emulate_machine).
        for key, name in (("emulate_country", "emulate_country_var"),
                          ("emulate_power", "emulate_power_var")):
            var = getattr(self.window, name, None)
            if var is not None:
                try:
                    self._settings[key] = var.get()
                except Exception:
                    pass
        for key in ("emulate_launch_hold", "emulate_rewind"):
            var = getattr(self.window, key + "_var", None)
            if var is not None:
                try:
                    self._settings[key] = bool(var.get())
                except Exception:
                    pass
        # Remember the window size + position for next launch, and whether it
        # was maximized — a maximized window has to come back maximized, not
        # as a loose window of the same size (a tester, after every auto
        # update).  While maximized the geometry to keep is the last NORMAL
        # one seen (the host's resize events), not the maximized rectangle.
        # Skip odd/tiny geometries so we never persist a window the user
        # can't see.
        try:
            maximized = self._window_is_maximized()
            geo = (self._last_normal_geometry if maximized
                   else self.root.winfo_geometry())
            gm = re.match(r"(\d+)x(\d+)", geo or "")
            if gm and int(gm.group(1)) >= 400 and int(gm.group(2)) >= 400:
                self._settings["window_geometry"] = geo
            self._settings["window_maximized"] = bool(maximized)
        except Exception:
            pass
        try:
            os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
            write_json_atomic(SETTINGS_FILE, self._settings)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Projects (batch 19: folder-scoped — the Project ▾ header menu)
    # ------------------------------------------------------------------

    def _project_paths_snapshot(self):
        return {
            "extract_input": self.window.extract_input_var.get().strip(),
            "extract_output": self.window.extract_output_var.get().strip(),
            "write_original": self.window.write_upd_var.get().strip(),
            "write_assets": self.window.write_assets_var.get().strip(),
            "write_output": self.window.write_output_var.get().strip(),
        }

    def _project_folder(self):
        """The active project folder (the collapsed assets/extract-output
        field), or ""."""
        return (self.window.write_assets_var.get() or "").strip()

    def _project_stamp(self):
        return time.strftime("%Y-%m-%d %H:%M")

    def _recent_projects(self):
        from .core import project_registry
        return project_registry.recent(self._settings, 8)

    def _registry_touch(self, folder):
        """Upsert *folder* in the known-projects registry.  Persistence
        rides on the caller's _save_settings()."""
        if App._queue_driving(self):
            return                      # opened by the build queue, not by the user
        from .core import project_registry
        project_registry.touch(
            self._settings, folder,
            manufacturer=(self._current_mfr.key if self._current_mfr
                          else ""),
            stamp=self._project_stamp())

    def _materialize_anchor(self, folder):
        """Write/refresh *folder*'s hidden project anchor from the current
        UI state.  THE batch-19 materialization primitive — called exactly
        when the app writes state into the folder (extract start, first
        staged change, explicit Save/New/Save As), never on read-only
        browsing.  Best-effort: a NAS hiccup or read-only folder must never
        fail the flow that triggered it."""
        from .core import project_file
        if (self._current_mfr is None or not folder
                or not os.path.isdir(folder)):
            return
        paths = self._project_paths_snapshot()
        name_var = getattr(self.window, "write_filename_var", None)
        write_filename = name_var.get().strip() if name_var else ""
        opts = self.window.get_extract_options()
        # Every per-project field (PROJECT_FIELDS) belongs in the anchor.
        # The JJP game ISO was once saved to settings.json but never written
        # HERE, while the restore reads the anchor first whenever a project
        # is open - so its box came back empty every time.  One table for
        # all of them is what keeps the next field from doing the same.
        fields = App.project_fields_state(self)
        # The Multi-boot tab's form belongs in the anchor for the same
        # reason the Emulate card does: it is per-project state, and the
        # global copy is only the no-project fallback.
        multiboot = self.multiboot_state()
        try:
            if project_file.has_anchor(folder):
                project_file.update_anchor(
                    folder,
                    manufacturer=self._current_mfr.key,
                    stock_image=paths["extract_input"],
                    # (the queue's own file name and build location stay out of the project: PAD-2291)
                    **({} if App._queue_driving(self) else
                       {"paths": paths, "write_filename": write_filename}),
                    extract_options=opts,
                    multiboot=multiboot,
                    saved_with=__version__,
                    **fields)
            else:
                # First anchor for this folder.  Compat rule: a custom Build
                # Location (anything but the derived <folder>/build) is
                # carried into the per-project override, so a pre-batch-19
                # setup keeps building to yesterday's location.
                default_build = os.path.normpath(
                    os.path.join(folder, "build"))
                out = paths["write_output"]
                build_dir = ("" if (not out or os.path.normpath(out)
                                    == default_build) else out)
                project_file.save(
                    project_file.anchor_path(folder),
                    manufacturer_key=self._current_mfr.key,
                    paths=paths,
                    extract_options=opts,
                    write_filename=write_filename,
                    app_version=__version__,
                    stock_image=paths["extract_input"],
                    build_dir=build_dir,
                    # save() writes explicit fields over *extra*, so a field
                    # only this app version knows rides in extra and format-2
                    # readers ignore it.
                    extra=dict(fields, multiboot=multiboot))
                self.window.append_log(
                    "This folder is now a project — picking it again "
                    "restores this whole setup.", "info")
        except OSError:
            return
        self._registry_touch(folder)
        self._set_loaded_project(folder)

    def _on_folder_state_written(self, folder):
        """Window hook: a sidecar/manifest was just written into *folder*
        (a staged change) — materialize the anchor if it doesn't exist."""
        from .core import project_file
        folder = (folder or "").strip()
        if folder and not project_file.has_anchor(folder):
            self._materialize_anchor(folder)
            self._save_settings()

    def _on_project_folder_picked(self, folder):
        """Window hook: the Extract tab's Project Folder browse picked
        *folder*.  If it's an anchored project (and not already the active
        one), auto-load it — the 1:1 folder↔project rule."""
        from .core import project_file
        folder = os.path.normpath((folder or "").strip())
        if not folder or not project_file.has_anchor(folder):
            return                     # plain folder — materializes later
        if (self._project_path
                and os.path.normcase(os.path.normpath(self._project_path))
                == os.path.normcase(folder)):
            return                     # already the active project
        self._open_project_folder_checked(folder)

    def _open_project_folder_checked(self, folder):
        """Open the project anchored in *folder*: confirm a manufacturer
        switch (it visibly flips the whole UI), offer the hydrate when it's
        archived, then apply.  Safe no-op mid-run."""
        from .core import project_file
        if self.window._is_running():
            return
        folder = os.path.normpath((folder or "").strip())
        try:
            data = project_file.load_anchor(folder)
        except (OSError, ValueError) as e:
            messagebox.showerror(
                "Open project", "Couldn't read the project in this "
                "folder:\n%s" % e)
            return
        mfr = get_manufacturer(data["manufacturer"])
        if mfr is None:
            messagebox.showerror(
                "Open project",
                "This project is for a manufacturer this app doesn't have "
                "loaded: %r" % data["manufacturer"])
            return
        if self._current_mfr is not mfr:
            if not messagebox.askyesno(
                    "Open project",
                    "%s is a %s project.\n\nSwitch to %s and open it?"
                    % (os.path.basename(folder), mfr.display, mfr.display)):
                return
        hydrate = False
        if data.get("archived"):
            # An archived project's extraction was deleted to save space;
            # opening it without refilling would show empty tabs (and the
            # staged-changes validator would prune entries whose slot files
            # are missing) — so hydrate-or-don't-open.
            if not messagebox.askyesno(
                    "Archived project",
                    "This project is archived — its extracted assets were "
                    "removed to save disk space (your edits are kept).\n\n"
                    "Re-extract now from the stock image to hydrate it?"):
                self.window.append_log(
                    "Archived project not opened (hydrate declined).",
                    "info")
                return
            hydrate = True
        self._apply_project_folder(folder, data)
        if hydrate:
            self._start_extract()

    def _warn_project_needs_admin(self, folder, platform=None):
        """PAD-1563: a project inside PAD's own install folder (Program
        Files) could be made while every launch was elevated (PAD-1081 had
        one).  PAD starts unelevated now, and Windows lets only an elevated
        program change files there, so saving to it would fail: say so once
        a session, the moment it opens.  Returns whether it warned."""
        if (platform or sys.platform) != "win32":
            return False
        from .core import update_slots
        from .core.admin import is_admin
        app_dir = update_slots.installed_app_dir()
        if not app_dir or is_admin():
            return False
        f = os.path.normcase(os.path.abspath(folder))
        a = os.path.normcase(os.path.abspath(app_dir))
        if not f.startswith(a.rstrip("\\/") + os.sep):
            return False
        warned = self.__dict__.setdefault("_admin_project_warned", set())
        if f in warned:
            return False
        warned.add(f)
        messagebox.showwarning(
            "Project inside PAD's install folder",
            "This project is inside PAD's own install folder:\n%s\n\n"
            "PAD starts without Administrator rights, and Windows lets only "
            "an elevated program change files there, so saving to it will "
            "fail.  Copy the project folder somewhere of your own (your "
            "Documents, say) and open it from there." % folder)
        return True

    def _apply_project_folder(self, folder, data):
        """Push an anchored project onto the UI: manufacturer, stock image,
        the folder itself (build location derives), options, file name."""
        from .core.admin import resolve_mapped_drive as _rmd
        data = App._recover_project(self, folder) or data
        # THE PROJECT BEING LEFT IS SAVED FIRST, before one line of this
        # method has replaced anything on screen - the Multi-boot tab's form
        # is per-project state that nothing else on this path writes (see
        # save_multiboot_state).  Skipped when the incoming folder IS the
        # active one: re-opening a project must not write it back over
        # itself.
        outgoing = (self._project_path or "").strip()
        if outgoing and os.path.normcase(os.path.normpath(outgoing)) != \
                os.path.normcase(os.path.normpath(folder)):
            App.save_project_state(self, outgoing)
        mfr = get_manufacturer(data["manufacturer"])
        if self._current_mfr is not mfr:
            self._on_manufacturer_change(mfr)
            self.window.show_mfr_view()
        self._warn_project_needs_admin(folder)
        self.window.extract_input_var.set(
            _rmd(str(data.get("stock_image") or "")))
        self.window.extract_output_var.set(_rmd(folder))
        self.window.set_extract_options(data.get("extract_options", {}))
        # Every per-project field (the Emulate card and its ticks, the JJP
        # ISO, the Spike 1 card, the Compare pair, the Partition Explorer's
        # image, the Mod Pack transfer) comes from THIS project, set even when
        # empty or absent: the field must show this project's state, not the
        # last one's.  The Write file name and build location likewise.
        App.apply_project_fields(self, data)
        App._adopt_project_write(self, folder, data)
        # ...and the Multi-boot tab's whole form, through the one spelling
        # the startup path uses, so an explicit Open and an ordinary launch
        # cannot come to disagree about which project's tab is on screen.
        self.restore_multiboot_state(folder, startup=False)
        self._registry_touch(folder)
        self._set_loaded_project(folder)
        self._save_settings()
        self.window.invalidate_asset_scans()
        self.window.append_log("Project loaded: %s" % folder, "success")

    def _close_active_project(self, quiet=False):
        """Point the UI at no project: clear the shared project-folder field
        (the Replace tabs mirror it), the title, and the saved restore
        state.  Used after archiving the open project — the tabs must not
        sit on files the archive just deleted, and a restart must not
        reopen the hollowed folder without its hydrate prompt."""
        self.window.extract_output_var.set("")
        self._set_loaded_project(None)
        self.window.invalidate_asset_scans()
        self._save_settings()
        if quiet:                               # PAD-2343: it opens again in a moment
            return
        self.window.append_log(
            "Project closed. Emulate, Key Server and Visual Pinball still "
            "work; open or make a project to change the game.", "info")

    def _close_project(self):
        """Project > Close project (PAD-1942): save the open project, then
        work with none, for jobs that need no project (Emulate, Key Server,
        Visual Pinball).  The tabs that keep their changes in a project lock
        until one is opened or made.  Safe no-op mid-run."""
        if self.window._is_running() or not self._project_folder():
            return
        App.save_project_state(self, self._project_path)
        self._close_active_project()

    def _save_project(self):
        """Project ▾ → Save: write the anchor into the active project
        folder.  No dialog — the folder IS the project (batch 19)."""
        folder = self._project_folder()
        if (self._current_mfr is None or self.window._is_running()
                or not folder):
            return
        if not os.path.isdir(folder):
            messagebox.showerror(
                "Save project",
                "The project folder doesn't exist:\n%s" % folder)
            return
        self._materialize_anchor(folder)
        self._save_settings()
        self.window.append_log("Project saved: %s" % folder, "success")

    def _load_project(self):
        """Project ▾ → Open…: pick a project FOLDER (the anchor file is
        hidden — the folder is the thing).  Routes legacy loose .pinproj
        files (batch 18, internal dev builds only) and offers to
        adopt a not-yet-project folder."""
        from .core import project_file
        if self.window._is_running():
            return
        folder = filedialog.askdirectory(
            title="Open project folder",
            initialdir=self._settings.get("project_dir") or None)
        if not folder:
            return
        folder = os.path.normpath(folder)
        self._settings["project_dir"] = os.path.dirname(folder)
        if project_file.has_anchor(folder):
            self._open_project_folder_checked(folder)
            return
        # Legacy loose file(s) saved by the batch-18 flow?
        try:
            loose = sorted(
                fn for fn in os.listdir(folder)
                if fn.lower().endswith(project_file.EXTENSION)
                and fn != project_file.ANCHOR_NAME)
        except OSError:
            loose = []
        if loose:
            try:
                self._apply_project_file(os.path.join(folder, loose[0]))
            except (OSError, ValueError) as e:
                messagebox.showerror(
                    "Open project", "Couldn't load the project:\n%s" % e)
            return
        if messagebox.askyesno(
                "Open project",
                "This folder isn't a project yet.\n\nUse it as the "
                "project folder anyway? (It becomes a project the first "
                "time you extract into it or stage a change.)"):
            self.window.extract_output_var.set(folder)
            self._save_settings()

    def _apply_project_file(self, path):
        """Load a LEGACY loose .pinproj (batch 18 — population: David +
        internal dev builds) under the collapsed batch-19 field model,
        then offer to anchor it into its project folder so the folder
        auto-loads from now on.  Raises OSError/ValueError for the caller's
        error dialog."""
        from .core import project_file
        from .core.admin import resolve_mapped_drive as _rmd
        data = project_file.load(path)
        mfr = get_manufacturer(data["manufacturer"])
        if mfr is None:
            raise ValueError(
                "This project is for a manufacturer this app doesn't have "
                "loaded: %r" % data["manufacturer"])
        # Switch onto the project's manufacturer (saves the old one's paths,
        # applies the new one's saved defaults + shows its view) — then the
        # project's own values override whatever that restored.
        if self._current_mfr is not mfr:
            self._on_manufacturer_change(mfr)
            self.window.show_mfr_view()
        paths = data.get("paths", {})
        # Field collapse: the folder the tabs actually used (write_assets)
        # wins as the project folder; the stock image feeds the mirrored
        # Input/Original pair; a saved custom write_output overrides the
        # derived <project>/build.
        folder = _rmd(str(paths.get("write_assets")
                          or paths.get("extract_output") or "").strip())
        self.window.extract_input_var.set(
            _rmd(str(data.get("stock_image") or "")))
        if folder:
            self.window.extract_output_var.set(folder)
        saved_out = str(paths.get("write_output") or "").strip()
        if saved_out:
            self.window.write_output_var.set(_rmd(saved_out))
        self.window.set_extract_options(data.get("extract_options", {}))
        name = str(data.get("write_filename") or "").strip()
        name_var = getattr(self.window, "write_filename_var", None)
        if name and name_var is not None:
            name_var.set(name)
        self._settings["project_dir"] = os.path.dirname(path)
        self._set_loaded_project(folder or path)
        self._save_settings()
        self.window.append_log("Project loaded: %s" % path, "success")
        if (folder and os.path.isdir(folder)
                and not project_file.has_anchor(folder)
                and messagebox.askyesno(
                    "Project",
                    "Anchor this project into its folder so picking the "
                    "folder auto-loads it from now on?\n\n%s" % folder)):
            self._materialize_anchor(folder)
            self._save_settings()

    def _set_loaded_project(self, path):
        """Remember the active project + show it in the title bar so juggling
        several versions stays legible at a glance.  Batch 19: *path* is the
        project FOLDER (legacy loose files pass their file path)."""
        self._project_path = path
        self._refresh_title()

    def _on_detected_game_change(self, caption):
        """The window detected a game on the Extract input (or lost it —
        *caption* None): show it in the title bar.  Batch 20 (a tester): the
        tab's "Detected: …" badge repeated the game name, the platform pill,
        and "card image"; the title bar states it once, with the firmware
        version where the plugin can recover one."""
        caption = (caption or "").strip() or None
        if caption != self._detected_caption:
            self._detected_caption = caption
            self._refresh_title()
        self._publish_project()

    def _refresh_title(self):
        """Compose the title bar: app + version, the dev checkout badge if
        the running checkout is an item worktree, then EITHER the loaded
        project's name OR the detected game (batch 21 — like most apps, a
        saved/loaded project names the window; the Stern official caption is
        the default only until a project exists.  Batch 20 put the detected
        game here; batch 19 the project)."""
        title = f"{APP_NAME} v{__version__}"
        if getattr(self, "_rig_badge", ""):
            title += "  [%s]" % self._rig_badge
        if self._checkout_badge:
            title += "  [%s]" % self._checkout_badge
        path = self._project_path
        if path:
            title += " — %s" % (os.path.basename(path.rstrip("\\/")) or path)
        elif self._detected_caption:
            title += " — %s" % self._detected_caption
        self.root.title(title)
        self._publish_project()

    def _publish_project(self):
        """The top bar's project chip and the recent-projects menu."""
        try:
            folder = self._project_folder() or ""
        except Exception:
            folder = ""
        name = os.path.basename(os.path.normpath(folder)) if folder else ""
        recents = []
        try:
            for entry in (self._recent_projects() or [])[:10]:
                path = entry.get("folder") if isinstance(entry, dict) \
                    else str(entry)
                if not path:
                    continue
                recents.append({
                    "folder": path,
                    "name": os.path.basename(os.path.normpath(path)),
                    "caption": (entry.get("caption") or ""
                                if isinstance(entry, dict) else ""),
                })
        except Exception:
            recents = []
        # PAD-1947: with no project the chip says "No project" and nothing
        # else; the game detected on the Extract input belongs to a project,
        # so naming it beside "No project" read as a contradiction.
        self.ctx.store.set("shell", project={
            "folder": folder, "name": name,
            "caption": (self._detected_caption or "") if folder else "",
            "is_project": bool(self._project_path),
        }, recent_projects=recents)

    # The New/Save As/Properties/Projects… dialogs live on the page
    # (webui/shellx_projects.py answers them); these only open them.

    def _new_project(self):
        self.ctx.bus.publish("open_dialog", name="project_new")

    def _save_project_as(self):
        self.ctx.bus.publish("open_dialog", name="project_save_as")

    def _open_project_properties(self):
        self.ctx.bus.publish("open_dialog", name="project_properties")

    def _open_project_relink(self):
        self.ctx.bus.publish("open_dialog", name="project_relink")

    def _open_project_manager(self):
        self.ctx.bus.publish("open_dialog", name="project_manager")

    def _on_show_log_history_change(self, show):
        """Persist the ⚙ "Show previous sessions in the log" toggle."""
        self._settings["show_log_history"] = bool(show)
        self._save_settings()

    def _on_scenes_own_colours_change(self, on):
        """Persist the ⚙ "Scenes: switched-off files in their own colors" toggle (PAD-325)."""
        self._settings["scenes_own_colours"] = bool(on)
        self._save_settings()

    def _on_agent_access_change(self, on):
        """Persist the ⚙ "Let AI agents control PAD" toggle (PAD-844)."""
        self._settings["agent_access"] = bool(on)
        self._save_settings()

    def _on_keep_awake_change(self, on):
        """Persist the gear's "Keep the PC awake while a job runs" (PAD-2291); a running job follows at once."""
        self._settings["keep_awake"] = bool(on)
        self._save_settings()
        self.jobs.settle()

    def _on_job_notice_change(self, on):
        """Persist the gear's "Notice when a job finishes" (PAD-2291)."""
        self._settings["job_notice"] = bool(on)
        self._save_settings()

    def _on_card_images_change(self, on):
        """Persist the gear's "Open card images with PAD" toggle (PAD-1514)."""
        self._settings["card_images"] = bool(on)
        self._save_settings()

    def _on_look_switches_change(self, switches):
        """Persist the Scenes and Video previews' overlay / files / screen switches
        (PAD-348: they came back all on at every launch)."""
        self._settings["look_switches"] = dict(switches)
        self._save_settings()

    def _on_compare_row_limit_change(self, choice):
        """Persist the Compare tab's "Rows per list" choice.

        How much of a change list you want to read is a habit, not a decision
        per pair of cards — a user who raised it once should not find it back
        at a dozen next time he opens the app."""
        self._settings["compare_row_limit"] = str(choice)
        self._save_settings()

    def _on_fda_acknowledge(self, acknowledged):
        """Persist the macOS FDA banner dismissal across restarts.

        Called from the window when the user clicks "Hide this
        notice" on the FDA banner, and also when we
        auto-acknowledge after the first successful Direct-SSD run.
        """
        self._settings["macos_fda_acknowledged"] = bool(acknowledged)
        self._save_settings()

    def _on_theme_change(self, _theme):
        self._save_settings()

    def _on_column_widths_change(self, widths):
        """Persist the Replace-tree column widths the user dragged so the layout
        survives a restart (a tester).  *widths* is ``{tree_key: {col: px}}``."""
        self._settings["column_widths"] = widths
        self._save_settings()

    def _on_flash_choices_change(self, blob):
        """Persist which Build / flash sections were last run, per
        manufacturer (``{mfr_key: {"build": bool, "write": bool}}``).  Saved
        immediately: the dialog is opened and used between runs, so there is
        no run-completion _save_settings() for it to ride on."""
        self._settings["flash_choices"] = blob
        self._save_settings()

    def _on_flashed_images_change(self, digests):
        """Persist the identities of the images a flash has finished writing
        onto an SD card (PAD-145), so "Only the boot menu" is ticked for them
        after a restart too - an hour-long flash is usually the last thing
        done before the app is closed."""
        self._settings["flashed_images"] = digests
        self._save_settings()

    def _on_donations_change(self, blob):
        """Persist the Animal shelters window's memory (PAD-754): that its
        once-only prompt has been shown, and the currency and name the form
        last used."""
        self._settings["donations"] = dict(blob or {})
        self._save_settings()

    def _on_report_change(self, blob):
        """Persist the Report a problem window's memory (PAD-780): the name
        and address the form last used, and the paths choice."""
        self._settings["report"] = dict(blob or {})
        self._save_settings()

    def _on_default_presets_change(self, blob):
        """Persist the Default Settings presets + which one auto-applies.
        *blob* = ``{"presets": {name: {AD_name: value}}, "active": name}``."""
        self._settings["default_settings_presets"] = blob
        self._save_settings()

    def _apply_spike1_default_settings(self, out, vals, source, ranges=None):
        """Bake staged/preset Spike 1 adjustment defaults into the built card's
        game ELF.  *vals* is ``{AD_<id>: value}`` (the same store both eras
        stage into) and *ranges* ``{AD_<id>: (min, max)}`` (PAD-750); Spike 1
        has no high-score board or menu widening, so only the numeric
        settings apply.  Returns True when *out* is a Spike 1 card (handled
        here), False to fall through to the Spike 2 path."""
        from .plugins.stern.formats import detect_spike1_game
        if detect_spike1_game(out) is None:
            return False
        from .plugins.stern import spike1

        def by_id(d, conv):
            got = {}
            for name, v in (d or {}).items():
                if isinstance(name, str) and name.startswith("AD_"):
                    try:
                        got[int(name[3:])] = conv(v)
                    except (TypeError, ValueError, IndexError):
                        pass
            return got
        overrides = by_id(vals, int)
        ranges = by_id(ranges, lambda p: (int(p[0]), int(p[1])))
        if overrides or ranges:
            try:
                n = spike1.write_game_elf_defaults(
                    out, overrides, log=self.window.append_log,
                    ranges_by_id=ranges)
                self.window.append_log(
                    "Applied %s (%d setting(s)) to the built Spike 1 image."
                    % (source, n), "success")
            except Exception as e:
                self.window.append_log(
                    "Couldn't apply %s to the Spike 1 build (%s) — you can "
                    "still set defaults on the Defaults tab." % (source, e),
                    "warning")
        return True

    def _apply_sam_default_settings(self, out, vals, source, ranges=None):
        """PAD-2424: write staged/preset default settings into a built SAM
        code update.  Returns True when *out* is one (handled here), False to
        fall through to the card eras."""
        from .plugins.stern import sam_adjustments
        if not sam_adjustments.is_sam_file(out):
            return False
        if not vals and not ranges:
            return True
        try:
            n = sam_adjustments.bake_file(out, vals or {}, ranges,
                                          log=self.window.append_log)
            if n:
                self.window.append_log(
                    "Applied %s (%d setting(s)) to the built game file. A "
                    "fresh machine, or one after a factory reset, starts "
                    "with them." % (source, n), "success")
        except Exception as e:
            self.window.append_log(
                "Couldn't apply %s to the game file (%s). They stay set on "
                "the Defaults tab for the next build." % (source, e),
                "warning")
        return True

    def _apply_spike3_default_settings(self, out, vals, source, ranges=None,
                                       names=None, expose=None):
        """PAD-1998: bake staged/preset default settings (and high-score
        initials / names) into a built Spike 3 card's game program, through
        its encrypted games volume.  Returns True when *out* is a Spike 3 card
        (handled here), False to fall through to the Spike 2 path."""
        from .plugins.stern import spike3
        # parity: dispatch, each era has its own card writer
        if not spike3.is_spike3_card(out):
            return False
        if not vals and not ranges and not names and not expose:
            return True
        try:
            from .plugins.stern import spike3_settings
            # PAD-2154: the menu reveal and the start volume ride along
            n = spike3_settings.bake(out, vals, ranges=ranges, names=names,
                                     log=self.window.append_log, expose=expose)
            if n:
                self.window.append_log(
                    "Applied %s (%d setting(s)) to the built Spike 3 card."
                    % (source, n), "success")
                self._defaults_baked = True
        except Exception as e:
            self.window.append_log(
                "Couldn't apply %s to the Spike 3 build (%s) — they stay "
                "set on the Defaults tab for the next build." % (source, e),
                "warning")
        return True

    def _defaults_for_run(self, assets_dir):
        """PAD-2140: what a non-Stern Write bakes into its build - the
        active Default Settings preset, then the project's staged settings
        and high-score names over it (``core.default_settings.for_run``).
        None for Stern (baked after the build, below) and for a maker the
        tab doesn't cover."""
        # parity: dispatch, Stern bakes defaults after the build, other makers inside it
        mfr = self._current_mfr
        if (mfr is None or getattr(mfr, "key", "") == "stern"
                or not getattr(mfr.capabilities, "settings_editor", False)):
            return None
        from .core import default_settings
        from .plugins.stern.adjustments import PRESET_RANGES_KEY
        blob = self._settings.get("default_settings_presets") or {}
        active = blob.get("active")
        preset = dict((blob.get("presets") or {}).get(active) or {})
        preset.pop(PRESET_RANGES_KEY, None)
        staged, names = {}, {}
        if assets_dir and os.path.isdir(assets_dir):
            try:
                staged = self.window.staged_default_settings(assets_dir)
                names = self.window.staged_high_scores(assets_dir)
            except AttributeError:
                pass
        want = default_settings.for_run(preset, staged, names)
        return None if default_settings.is_empty(want) else want

    def _hand_default_settings(self, pipeline, assets_dir):
        self._defaults_baked = False
        want = self._defaults_for_run(assets_dir)
        if want is None or not hasattr(pipeline, "default_settings"):
            return
        pipeline.default_settings = want
        self._defaults_baked = True

    def _apply_active_preset_to_build(self):
        """After a successful Stern build, bake the active Default Settings
        preset into the output card image (only the adjustments that title
        actually has, each clamped to its range).  Best-effort + logged; a
        Direct-SSD device output (not a file) is skipped."""
        mfr = self._current_mfr
        if mfr is None or not getattr(mfr.capabilities, "settings_editor",
                                      False):
            return
        # parity: dispatch, Stern bakes defaults after the build, other makers inside it
        if getattr(mfr, "key", "stern") != "stern":
            return          # PAD-2140: baked inside the build itself
        from .plugins.stern.adjustments import PRESET_RANGES_KEY
        blob = self._settings.get("default_settings_presets") or {}
        active = blob.get("active")
        vals = dict((blob.get("presets") or {}).get(active) or {})
        # PAD-750: a preset's changed ranges ride in the same record
        ranges = vals.pop(PRESET_RANGES_KEY, None) or {}
        if not vals and not ranges:
            return
        try:
            out = self.window._target_write_path()
        except Exception:
            out = None
        if not out or not os.path.isfile(out):
            return
        if self._apply_sam_default_settings(
                out, vals, "Default Settings preset \"%s\"" % active,
                ranges=ranges):
            return
        if self._apply_spike1_default_settings(
                out, vals, "Default Settings preset \"%s\"" % active,
                ranges=ranges):
            return
        if self._apply_spike3_default_settings(
                out, vals, "Default Settings preset \"%s\"" % active,
                ranges=ranges):
            return
        try:
            from .plugins.stern.adjustments import resolve_overrides
            from .plugins.stern.explorer import CardImage
            with CardImage(out) as c:
                table, part, path = c.adjustment_table()
                overrides, ranges = resolve_overrides(
                    lambda n: table.get(n) if n in table.by_name else None,
                    vals, ranges)
                if overrides or ranges:
                    n, _ref = c.write_adjustment_defaults(
                        part, path, table, overrides,
                        log=self.window.append_log, ranges=ranges)
                    self.window.append_log(
                        "Applied Default Settings preset \"%s\" (%d setting(s)) "
                        "to the built image." % (active, n), "success")
                    self._defaults_baked = True
        except Exception as e:
            self.window.append_log(
                "Couldn't apply the Default Settings preset \"%s\" to the "
                "build (%s) — you can still set defaults on the Defaults tab."
                % (active, e), "warning")

    def _note_defaults_on_machine(self):
        """PAD-1690: say what the settings just baked in do on a machine.  They
        are the card's defaults: a fresh card or a factory reset starts with
        all of them, but a machine that already has settings takes a new
        default only for a setting it still has at the old one, and keeps any
        changed on it (emulator-proven, plugins/stern/machine_settings.py).
        A reporter read the build's "Applied" as the machine's settings."""
        # parity: dispatch, Stern bakes defaults after the build, other makers inside it
        if getattr(self._current_mfr, "key", "stern") != "stern":
            self.window.append_log(
                "The build carries your default settings. A fresh machine, "
                "or one after a factory reset, starts with them. A machine "
                "that already has settings of its own keeps those.", "info")
            return
        from .plugins.stern.machine_settings import RESET_PATH
        self.window.append_log(
            "These are the card's default settings. A fresh card starts with "
            "them; a machine that already has settings takes each new default "
            "only for a setting it still has at the old one, and keeps any "
            "setting changed on the machine (a Send to the machine names "
            "those). %s on the machine puts every setting to this card's "
            "defaults (audits and high scores stay)." % RESET_PATH, "info")

    def _apply_staged_settings_to_build(self):
        """After a successful Stern build, bake the assets folder's staged
        default settings (Defaults tab → Apply at Next Build) into the output
        card image.  Mirrors :meth:`_apply_active_preset_to_build`; runs after
        it so staged values override the standing preset.  The staging is kept
        (a rebuild gets it again, like every other staged change) until the
        user clears it on the Defaults tab."""
        mfr = self._current_mfr
        if mfr is None or not getattr(mfr.capabilities, "settings_editor",
                                      False):
            return
        # parity: dispatch, Stern bakes defaults after the build, other makers inside it
        if getattr(mfr, "key", "stern") != "stern":
            return          # PAD-2140: baked inside the build itself
        assets_dir = self.window.write_assets_var.get().strip()
        if not assets_dir or not os.path.isdir(assets_dir):
            return
        vals = self.window.staged_default_settings(assets_dir)
        ranges = self.window.staged_setting_ranges(assets_dir)
        names = self.window.staged_high_scores(assets_dir)
        expose = self.window.staged_menu_expose(assets_dir)
        # PAD-755: give a Home Edition its coin door
        try:
            coin = bool(self.window.staged_coin_door(assets_dir))
        except AttributeError:
            coin = False
        # PAD-786: a final wizard that does not end the game
        try:
            wizard = bool(self.window.staged_final_wizard(assets_dir))
        except AttributeError:
            wizard = False
        # PAD-1010: unlock the topper-only features without the topper
        try:
            topper = bool(self.window.staged_topper(assets_dir))
        except AttributeError:
            topper = False
        if not vals and not ranges and not names and not expose and not coin \
                and not wizard and not topper:
            return
        try:
            out = self.window._target_write_path()
        except Exception:
            out = None
        if not out or not os.path.isfile(out):
            return
        if self._apply_sam_default_settings(
                out, vals, "staged default setting(s)", ranges=ranges):
            return
        if self._apply_spike1_default_settings(
                out, vals, "staged default setting(s)", ranges=ranges):
            return
        if self._apply_spike3_default_settings(
                out, vals, "staged default setting(s)", ranges=ranges,
                names=names, expose=expose):
            return
        try:
            from .plugins.stern.adjustments import resolve_overrides
            from .plugins.stern.explorer import CardImage
            with CardImage(out) as c:
                table, part, path = c.adjustment_table()
                # PAD-750: a changed range is written with the defaults, and
                # each value is pulled into the range it will have
                overrides, ranges = resolve_overrides(
                    lambda n: table.get(n) if n in table.by_name else None,
                    vals, ranges)
                # Item 145: a timer the Modes tab staged is in the build already
                # (the Write puts it in the game program on every path).
                # Writing it again would only change the file, so the next
                # Write could not update this build in place.
                # (Only with the preview switch on: off, the Write put nothing of
                # the Modes tab's in the program, and every staged setting goes
                # through here as it always has.)
                try:
                    from .plugins.stern import mode_write as _mode_write
                    from .plugins.stern import stock_modes as _stock_modes
                    if _mode_write.preview_on():
                        for name in _stock_modes.settings_already_built(
                                assets_dir, table, overrides):
                            overrides.pop(name, None)
                except Exception:
                    pass
                # Staged high-score initials / player names (batch 22) ride
                # into the SAME ELF write as the numeric defaults.  A slot the
                # built image doesn't have (a version change since staging) is
                # skipped rather than failing the whole apply.
                hstd, name_overrides = None, {}
                if names:
                    from .plugins.stern.high_scores import HighScoreDefaults
                    try:
                        hstd = HighScoreDefaults(
                            c.read_firmware(part, path), table)
                        have = hstd.by_label()
                        name_overrides = {k: v for k, v in names.items()
                                          if k in have}
                        missing = len(names) - len(name_overrides)
                        if missing:
                            self.window.append_log(
                                "%d staged high-score slot(s) aren't in this "
                                "image and were skipped." % missing, "warning")
                    except Exception as e:
                        self.window.append_log(
                            "Couldn't read this image's high-score board "
                            "(%s) — its initials/names were not applied." % e,
                            "warning")
                # Widening the operator menu's Feature Adjustments page so the
                # machine will show its hidden/debug settings (a tester).  It is
                # staged by NAME, like the settings themselves, so a rebuild on
                # a different game version can't silently expose whatever that
                # id happens to mean there — an image that doesn't have the
                # setting, or whose menu can't be read, is skipped and said so.
                menu_last_id, menu_plan, n_exposed = None, None, 0
                if expose:
                    from .plugins.stern import menu_visibility
                    menu_plan = menu_visibility.widen_plan(table)
                    idx = table.by_name.get(expose)
                    cands = (menu_plan or {}).get("candidates") or []
                    if idx is not None and any(cd["id"] == idx
                                               for cd in cands):
                        menu_last_id = idx
                        n_exposed = sum(1 for cd in cands if cd["id"] <= idx)
                    else:
                        self.window.append_log(
                            "This image's operator menu can't be opened up to "
                            "\"%s\" (it isn't one of this build's hidden "
                            "settings) — the rest of the staged defaults were "
                            "still applied." % expose, "warning")
                if (overrides or ranges or name_overrides
                        or menu_last_id is not None or coin or wizard or topper):
                    n, _ref = c.write_adjustment_defaults(
                        part, path, table, overrides,
                        high_scores=hstd, name_overrides=name_overrides,
                        menu_last_id=menu_last_id, menu_plan=menu_plan,
                        log=self.window.append_log, ranges=ranges,
                        coin_door=coin, final_wizard=wizard, topper=topper)
                    if n:
                        self.window.append_log(
                            "Applied %d staged default setting(s) to the built "
                            "image (Defaults tab)." % n, "success")
                        self._defaults_baked = True
                    if menu_last_id is not None:
                        self.window.append_log(
                            "The machine's Adjustments menu will now show %d "
                            "setting(s) it normally hides, through \"%s\"."
                            % (n_exposed, expose), "success")
        except Exception as e:
            self.window.append_log(
                "Couldn't apply the staged default settings to the build "
                "(%s) — they stay staged; the Defaults tab can also write "
                "them into an image directly." % e, "warning")

    def _on_admin_warning_collapsed_change(self, collapsed):
        """Persist whether the admin-warning body is collapsed so a returning
        user who's read it once keeps it minimised (a tester)."""
        self._settings["admin_warning_collapsed"] = bool(collapsed)
        self._save_settings()

    # Advanced audio options (Audio tab -> Advanced...).  Experiment levers
    # for the Spike 2 trigger-pop hunt: each maps to a PAD_STERN_* env var the
    # Stern encoder reads, and a value at its default clears the var so the
    # engine baseline stays authoritative.
    # Blip-free callouts are not here any more: they are always on (PAD-523),
    # so a "blip_free" / "blip_free_optin" left in an older settings.json is
    # ignored and never reaches PAD_STERN_BLIP_FREE.  Longer and shorter
    # replacements went the same way (PAD-843): always on, so an "audio_grow"
    # left in an older settings.json is ignored too.
    _AUDIO_ADV_DEFAULTS = {
        "head_mode": "encode", "leadout": "silence", "previews": False,
        "experiment_idxs": "", "slot_seed": False, "slot_seed_db": 65,
        "loudness": "match", "loudness_db": 0,
    }

    def _apply_audio_advanced_env(self, cfg):
        """Mirror the Advanced audio options into the encoder env vars (env
        because spawned encode workers inherit os.environ, so serial and
        parallel writes agree without threading knobs through signatures)."""
        d = dict(self._AUDIO_ADV_DEFAULTS)
        d.update({k: v for k, v in (cfg or {}).items() if v is not None})

        def setenv(name, val):
            if val is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = str(val)

        # Retired shaper knobs (fade / level cap / treble roll-off — removed
        # with the match-to-callouts option, feedback batch 20): explicitly
        # cleared so a stale persisted experiment from an old session can
        # never silently shape a card built today.
        setenv("PAD_STERN_FADE_MS", None)
        setenv("PAD_STERN_HEADROOM", None)
        setenv("PAD_STERN_LOWPASS_HZ", None)
        setenv("PAD_STERN_HEAD_MODE",
               "stock" if d.get("head_mode") == "stock" else None)
        setenv("PAD_STERN_LEADOUT",
               "stock" if d.get("leadout") == "stock" else None)
        idxs = str(d.get("experiment_idxs") or "").strip()
        setenv("PAD_STERN_EXPERIMENT_IDXS", idxs or None)
        # Replacement loudness.  "match" (the engine baseline) leaves the var
        # unset so spawned encode workers and headless callers, which never go
        # through this dialog, keep building what they always built.
        # PAD-2486: "own" is the makers' that can keep a file's own level; a
        # Spike 2 or Spike 3 build reads the first var alone and normalizes.
        from .core import audio_balance as AB
        how = AB.level_how(d)
        setenv("PAD_STERN_MATCH_LOUDNESS", None if how == AB.MATCH else "0")
        setenv(AB.OWN_ENV, "1" if how == AB.OWN else None)
        try:
            ldb = int(d.get("loudness_db") or 0)
        except (TypeError, ValueError):
            ldb = 0
        setenv("PAD_STERN_MATCH_GAIN_DB", max(min(ldb, 12), -12) or None)
        # Anti-pop codec seed: a negative dBFS level enables it; a positive
        # "slot_seed_db" in the config is the magnitude (60 -> -60 dBFS).
        if d.get("slot_seed"):
            try:
                mag = abs(int(d.get("slot_seed_db") or 65))
            except (TypeError, ValueError):
                mag = 65
            setenv("PAD_STERN_SLOT_SEED_DB", -max(min(mag, 90), 40))
        else:
            setenv("PAD_STERN_SLOT_SEED_DB", None)
        # Replacements longer or shorter than their slot are always on
        # (PAD-843): the engine's default with PAD_STERN_AUDIO_GROW unset, so
        # nothing here sets it, and a support-set "0" is left alone.

    def _on_audio_advanced_change(self, cfg):
        """Persist + apply the Advanced audio options."""
        self._settings["audio_advanced"] = dict(cfg or {})
        self._apply_audio_advanced_env(cfg)
        self._save_settings()
        self._early_poke()

    #: Settings key for the Write tab's "grow the game program for longer
    #: text" option (the old spike2 longer program text notes).  Default ON.
    _TEXT_GROW_KEY = "text_grow"

    def _text_grow_setting(self):
        """The persisted grow option (True when never set)."""
        val = self._settings.get(self._TEXT_GROW_KEY)
        return True if val is None else bool(val)

    @staticmethod
    def _apply_text_grow_env(on):
        """Mirror the grow option into ``PAD_STERN_TEXT_GROW`` ("1" / "0"):
        the engine's over-long program-text edits take the new-segment path
        only when it reads "1"; "0" makes them skip with a named reason and
        leaves every fitting edit patched in place.  Env, like the audio
        options, so spawned workers and the emulator's override build see
        the same answer without threading a flag through every signature."""
        os.environ["PAD_STERN_TEXT_GROW"] = "1" if on else "0"

    def _on_text_grow_change(self, on):
        """Persist + apply the Write tab's grow option."""
        if not App._queue_driving(self):
            self._settings[self._TEXT_GROW_KEY] = bool(on)
        self._apply_text_grow_env(bool(on))
        self._save_settings()

    #: Settings key for the Write tab's "SD card size" (Stern Spike 2,
    #: plugins/stern/card_size.py): "" builds at the original's size, "8G" /
    #: "16G" / "32G" grows the card's games partition to that class, "16S" builds for
    #: a 16 GB SD card a little short of Stern's 16 GB image (PAD-465), "64G"
    #: for a 64 GB SD card (card_size.BIG, no Stern class).
    _CARD_SIZE_KEY = "card_size"
    #: card_size.ENV, spelled out so the setting is applied before (and
    #: without) the Stern plugin being imported.
    _CARD_SIZE_ENV = "PAD_STERN_CARD_SIZE"
    #: "128G" / "256G": a Spike 3 card's (spike3_card_size.CHOICES)
    _CARD_SIZES = ("8G", "16S", "16G", "32G", "64G", "128G", "256G")

    @classmethod
    def _norm_card_size(cls, val):
        """A saved or chosen card size: one of :attr:`_CARD_SIZES`, anything else "".
        Always "" where a card can't be grown (macOS: no loop devices, and
        the Write tab doesn't offer the option there)."""
        from .webui.tabs.write import card_size_supported
        val = val.strip().upper() if isinstance(val, str) else ""
        if not card_size_supported():
            return ""
        return val if val in cls._CARD_SIZES else ""

    def _card_size_setting(self):
        """The persisted SD card size ("" when never set)."""
        return self._norm_card_size(self._settings.get(self._CARD_SIZE_KEY))

    @classmethod
    def _apply_card_size_env(cls, choice):
        """Mirror the SD card size into ``PAD_STERN_CARD_SIZE``.  Same
        polarity rule as the audio options: the original's own size leaves
        the var UNSET, so spawned workers and headless callers, which never
        see the Write tab, build what they always built."""
        choice = cls._norm_card_size(choice)
        if choice:
            os.environ[cls._CARD_SIZE_ENV] = choice
        else:
            os.environ.pop(cls._CARD_SIZE_ENV, None)

    def _on_card_size_change(self, choice):
        """Persist + apply the Write tab's SD card size."""
        choice = self._norm_card_size(choice)
        if not App._queue_driving(self):
            self._settings[self._CARD_SIZE_KEY] = choice
        self._apply_card_size_env(choice)
        self._save_settings()

    #: Settings key for the Write tab's "Make the image as small as it can
    #: be" (PAD-467, card_size.fit_image).  Default off.
    _CARD_FIT_KEY = "card_fit"
    #: card_size.FIT_ENV, spelled out as _CARD_SIZE_ENV is.
    _CARD_FIT_ENV = "PAD_STERN_CARD_FIT"

    def _card_fit_setting(self):
        """The persisted "as small as it can be" (False when never set, and
        always where a card can't be resized: macOS)."""
        from .webui.tabs.write import card_size_supported
        return (bool(self._settings.get(self._CARD_FIT_KEY))
                and card_size_supported())

    @classmethod
    def _apply_card_fit_env(cls, on):
        """Mirror "as small as it can be" into ``PAD_STERN_CARD_FIT``: "1"
        when ticked, else UNSET, so a headless caller builds what it always
        built (the SD card size's polarity rule)."""
        if on:
            os.environ[cls._CARD_FIT_ENV] = "1"
        else:
            os.environ.pop(cls._CARD_FIT_ENV, None)

    def _on_card_fit_change(self, on):
        """Persist + apply the Write tab's "as small as it can be"."""
        if not App._queue_driving(self):
            self._settings[self._CARD_FIT_KEY] = bool(on)
        self._apply_card_fit_env(bool(on))
        self._save_settings()

    #: Settings key for the free room "as small as it can be" keeps
    #: (PAD-1821, card_size.FIT_SPARE_CHOICES: "" the least, else GB).
    _CARD_FIT_SPARE_KEY = "card_fit_spare"
    #: card_size.FIT_SPARE_ENV, spelled out as _CARD_FIT_ENV is.
    _CARD_FIT_SPARE_ENV = "PAD_STERN_CARD_FIT_SPARE"

    def _card_fit_spare_setting(self):
        """The persisted free room to keep ("" when never set)."""
        from .plugins.stern.card_size import norm_fit_spare
        return norm_fit_spare(self._settings.get(self._CARD_FIT_SPARE_KEY))

    @classmethod
    def _apply_card_fit_spare_env(cls, choice):
        """Mirror the free room to keep into ``PAD_STERN_CARD_FIT_SPARE``,
        UNSET for the least, so a headless caller keeps what it always
        kept."""
        from .plugins.stern.card_size import norm_fit_spare
        choice = norm_fit_spare(choice)
        if choice:
            os.environ[cls._CARD_FIT_SPARE_ENV] = choice
        else:
            os.environ.pop(cls._CARD_FIT_SPARE_ENV, None)

    def _on_card_fit_spare_change(self, choice):
        """Persist + apply the Write tab's free room to keep."""
        from .plugins.stern.card_size import norm_fit_spare
        choice = norm_fit_spare(choice)
        if not App._queue_driving(self):
            self._settings[self._CARD_FIT_SPARE_KEY] = choice
        self._apply_card_fit_spare_env(choice)
        self._save_settings()

    def _apply_audio_preview_env(self, output_path):
        """Point ``PAD_STERN_PREVIEW_DIR`` next to this build's output when
        machine-render previews are enabled (Advanced audio options), so the
        encoder drops idxNNNN_machine_render.wav files there; cleared
        otherwise so a stale dir never collects files from a later build."""
        cfg = self._settings.get("audio_advanced") or {}
        # parity: the audio preview renders come from Stern's sound encoder only
        on = (bool(cfg.get("previews"))
              and self._current_mfr is not None
              and self._current_mfr.key == "stern"
              and bool(output_path))
        if on:
            base = os.path.splitext(os.path.basename(output_path))[0]
            os.environ["PAD_STERN_PREVIEW_DIR"] = os.path.join(
                os.path.dirname(output_path) or ".",
                base + "_machine_previews")
        else:
            os.environ.pop("PAD_STERN_PREVIEW_DIR", None)

    def _on_audio_profile_request(self, assets_dir):
        """Audio tab -> "Profile vs stock": characterize every sound in the
        extract folder and compare replacements against their stock originals
        (core.audio_profile), on a worker thread.

        Drives the main progress bar per sound and logs an unmistakable
        completion line — a big extract over a NAS runs for a minute-plus and
        used to look idle the whole time (feedback batch 20)."""
        if not assets_dir or not os.path.isdir(assets_dir):
            self.msg_queue.put(LogMsg(
                "Profile vs stock: scan an extract folder on the Audio tab "
                "first.", "warning"))
            return

        mfr = self._current_mfr
        # Runs on the UI loop (button command), so touching the button
        # directly here is safe; the worker re-enables it via UiCallMsg.
        btn = getattr(self.window, "_audio_profile_btn", None)
        if btn is not None:
            if str(btn.cget("state")) == "disabled":
                return          # already profiling — ignore the double-click
            btn.configure(state="disabled")

        def _log(msg, level="info"):
            self.msg_queue.put(LogMsg(msg, level))

        def _progress(i, total, name):
            self.msg_queue.put(ProgressMsg(
                i, total, "Profiling sound %d of %d — %s" % (i + 1, total,
                                                             name)))

        def _run():
            t0 = time.monotonic()
            try:
                from .core import audio_profile
                audio_profile.run(mfr, assets_dir, _log, progress=_progress)
                _log("Profile vs stock finished in %.1f s." %
                     (time.monotonic() - t0), "success")
            except Exception as e:
                _log("Profile vs stock failed: %s" % e, "error")
            finally:
                self.msg_queue.put(ProgressMsg(0, 1, "Ready"))
                if btn is not None:
                    self.msg_queue.put(UiCallMsg(
                        lambda: btn.configure(state="normal")))

        self.msg_queue.put(LogMsg(
            "Profiling sounds under %s ..." % assets_dir, "info"))
        threading.Thread(target=_run, daemon=True).start()

    def _on_voice_quality_change(self, model_size):
        """Persist the ⚙-menu voice-recognition quality pick (the
        faster-whisper model Auto-name call-outs transcribes with), and log
        whether that model is already downloaded — a quality bump otherwise
        silently implies a multi-GB download on the next extract (David:
        "log the status of that download when it is selected")."""
        self._settings["voice_quality"] = model_size
        self._save_settings()
        try:
            from .core.transcribe import whisper_model_cached, \
                _MODEL_APPROX_MB
            if whisper_model_cached(model_size):
                self.window.append_log(
                    f"Voice recognition quality set to {model_size} — "
                    f"model already downloaded, ready to use.", "info")
            else:
                approx = _MODEL_APPROX_MB.get(model_size)
                size = f" (~{approx} MB)" if approx else ""
                self.window.append_log(
                    f"Voice recognition quality set to {model_size} — "
                    f"model not downloaded yet{size}; it downloads once, "
                    f"automatically, on the next Auto-name call-outs run.",
                    "info")
        except Exception:
            pass
