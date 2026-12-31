"""The app-wide menus, windows and banners (not a rail tab; ns ``shellx``).

What the Tk ``MainWindow`` kept around the notebook, on the page:

* the gear Settings menu (update check + interval, disk space, logs,
  clearing the downloaded voice models, prerequisites, preview features, the
  disclaimer) as ``shell.settings_items`` + ``window.settings_actions``;
* the voice recognition quality (``voice_quality`` + ``voice_choices``), which
  the Extract tab shows beside Auto-name call-outs (PAD-460);
* the green ? "Tips for this tab" window (``webui/help_content.py``);
* the Report a problem window (``shellx_report.py``, PAD-780);
* the Project menu's windows (``shellx_projects.py``) and Manage disk space
  (``shellx_disk.py``), and the top bar's Reset... (``shellx_reset.py``, PAD-569);
* updates: the blue banner, the "Up to date" answer, the download progress
  window (``show_update_banner`` & co, which the run logic calls);
* the amber "source image changed" banner on the asset-editing tabs;
* the log drawer's extras (previous sessions above a cut line, Save As, the
  on-disk logs), the picker's cards and the prerequisites strip's facts;
* My machines on the picker's home (``shellx_machines.py``, PAD-783);
* the Getting started page (``shellx_getting_started.py``, PAD-813) and its
  Show me walks (``shellx_show_me.py``, PAD-2606).

The page half is ``static/js/shell.js`` (menus, strip, picker, log drawer)
and ``static/js/shellx_dialogs.js`` (the windows).
"""

import logging
import os
import sys
import threading
import time
import types

from ... import __version__
from ...core import session_log
from .. import compat
from ..picker_data import MFR_VISUALS, peek_text, tooltip_text
from ..shellx_apron import ApronMixin
from ..shellx_translite import TransliteMixin
from ..shellx_audits import AuditsMixin
from ..shellx_service import ServiceMixin
from ..shellx_cards import CardsMixin
from ..shellx_card_tip import CardTipMixin
from ..shellx_disk import DiskMixin
from ..shellx_olddistro import OldDistroMixin
from ..shellx_machines import MachinesMixin
from ..shellx_get import GetMixin
from ..shellx_netlook import NetLookMixin
from ..shellx_donations import DonationsMixin
from ..shellx_agent import AgentMixin
from ..shellx_games import GamesMixin
from ..shellx_getting_started import GettingStartedMixin
from ..shellx_show_me import ShowMeMixin
from ..shellx_compare import CompareMixin
from ..shellx_projects import ProjectsMixin
from ..shellx_reel import ReelMixin
from ..shellx_report import ReportMixin
from ..shellx_reset import ResetMixin
from ..shellx_team import TeamMixin
from ..shellx_timemachine import TimeMachineMixin
from ..update_interval import (UPDATE_INTERVAL_CHOICES,
                               normalize_update_interval)
from ...core.updater import (AUTO_DOWNLOAD_DEFAULT, AUTO_DOWNLOAD_KEY,
                              AUTO_DOWNLOAD_TIP)
from ...core.old_versions import (OLD_VERSIONS_CHOICES, OLD_VERSIONS_TIP,
                                  normalize_old_versions, running_appimage)
from ..autosave_interval import (AUTOSAVE_INTERVAL_CHOICES, AUTOSAVE_TIP,
                                 normalize_autosave_interval)
from .base import TabService, rpc

log = logging.getLogger(__name__)

# Voice recognition quality, picked beside Auto-name call-outs on the Extract
# tab (PAD-460: it used to hide in the ⚙ menu, where a regular user never found
# it): the faster-whisper model call-outs are transcribed with.  The first entry
# is the default.
VOICE_QUALITY_CHOICES = (
    ("tiny.en", "Standard — fastest (~75 MB model)"),
    ("small.en", "High — better accuracy, ~4× slower (~500 MB model)"),
    ("medium.en", "Highest — best accuracy, ~10× slower (~1.5 GB model)"),
)
#: the tabs the stale-source banner shows on (MainWindow._on_tab_changed)
ASSET_TAB_KEYS = ("Write", "Replace Audio", "Replace Video",
                  "Replace Images", "Replace Text")

#: previous-session lines seeded above the log's cut line (Tk LOG_SEED_LINES)
LOG_SEED_LINES = 600

#: the PAD Discord server (PAD-815): the top bar's Discord button and
#: Settings > Join our Discord open it.  A permanent invite (never expires,
#: no use limit) into #read-me-first, made by the PAD bot.
DISCORD_URL = "https://discord.gg/343hTHykka"
#: the PAD server, and its custom-code-list channel where games are shared
#: (PAD-2388)
DISCORD_SERVER_ID = "1550540055930732584"
CUSTOM_CODE_CHANNEL_ID = "1568320788673863851"
#: PAD's GitHub page (PAD-1865): the Animal shelters window's Star on GitHub.
GITHUB_URL = "https://github.com/davidvanderburgh/pinball-asset-decryptor"

#: ⚙ → Let AI agents control PAD (PAD-844)
AGENT_PANEL_TIP = (
    "Adds a chat with your own AI agent (Claude Code, Codex, Gemini CLI and "
    "others) to the right of the tabs, and its robot button to the top bar. "
    "On by default. No agent starts until you pick one and write to it.")
AGENT_ACCESS_TIP = (
    "Lets an AI agent on this PC (one that supports MCP servers, such as "
    "Claude or Cursor) use PAD for you while PAD is open: find and change "
    "pictures, sounds, videos, text and scenes, and run builds "
    "through the same checks as clicking. Off by default; only programs "
    "running as you on this PC can reach it.")

DISK_WARNING_TIP = (
    "Shows a warning each time PAD's disk space passes another %d GiB. "
    "On by default.")

KEEP_AWAKE_TIP = ("Stops the computer going to sleep until the job ends. The screen can still turn off. On by "
                  "default.")
JOB_NOTICE_TIP = ("Shows a desktop notice when a job of more than a minute ends and this window is not in front. Every "
                  "build in the build queue gets one. On by default.")
KEPT_JJP_TIP = ("PAD keeps the last Jersey Jack games it unpacked, so the next build of one starts sooner. "
                "This deletes them to free disk space.")
CARD_IMAGES_TIP = (
    "Double-click a .raw card image, or right-click a .raw, .img or .iso "
    "and pick Write to a card with PAD: PAD opens on that machine's write "
    "dialog with the image in it. Right-click a .raw or .img and pick "
    "Compact with PAD to store that card compact where it is: a small "
    "window shows it, and PAD itself does not start. A compact .raw has a "
    "green badge on its icon. Off until you tick it. .img and .iso "
    "still mount on a "
    "double-click, as Windows does for every disc image.")


def update_action_verb(installer):
    """main_window._update_action_verb: Linux downloads an AppImage and
    installs nothing, so its button says so."""
    if (installer or {}).get("kind") == "appimage":
        return "Download update"
    return "Install update"


def _peek_and_tip(mfr):
    try:
        return peek_text(mfr.games), tooltip_text(mfr)
    except Exception:                                   # noqa: BLE001
        names = [g.display for g in mfr.games]
        return ", ".join(names[:4]), "\n".join([mfr.display, ""] + names)


def _visuals():
    return dict(MFR_VISUALS)


class ShellExtras(ProjectsMixin, CompareMixin, ReelMixin, ApronMixin, TransliteMixin, MachinesMixin, AuditsMixin, ServiceMixin, GetMixin, NetLookMixin, DiskMixin, OldDistroMixin, CardsMixin, CardTipMixin, ResetMixin, TeamMixin, TimeMachineMixin,
                  DonationsMixin, ReportMixin, GettingStartedMixin, ShowMeMixin, AgentMixin, GamesMixin, TabService):
    ns = "shellx"
    key = ""
    label = ""
    group = ""
    icon = ""
    exports = (
        "voice_quality_var", "update_interval_var", "autosave_interval_var",
        "old_versions_var", "update_auto_download_var",
        "show_log_history_var", "keep_awake_var", "job_notice_var",
        "scenes_own_colours_var", "agent_access_var", "card_images_var",
        "set_update_check_running", "show_update_banner",
        "show_up_to_date_toast", "open_update_download_dialog",
        "apply_preview_features",
        "note_card_written", "games_look", "games_add_file", "games_built",
    )

    def __init__(self, window):
        super().__init__(window)
        cb = window.cb
        vq = cb.get("initial_voice_quality")
        if vq not in {v for v, _ in VOICE_QUALITY_CHOICES}:
            vq = VOICE_QUALITY_CHOICES[0][0]
        self.voice_quality_var = self.var("voice_quality", "str", vq)
        self.update_interval_var = self.var(
            "update_interval", "int",
            normalize_update_interval(cb.get("initial_update_interval")))
        self.old_versions_var = self.var(
            "old_versions", "int",
            normalize_old_versions(cb.get("initial_old_versions")))
        # PAD-1024: fetch a found update while the user works
        self.update_auto_download_var = self.var(
            "update_auto_download", "bool",
            bool(cb.get("initial_update_auto_download",
                        AUTO_DOWNLOAD_DEFAULT)))
        self.autosave_interval_var = self.var(
            "autosave_interval", "int",
            normalize_autosave_interval(cb.get("initial_autosave_interval")))
        self.show_log_history_var = self.var(
            "show_log_history", "bool",
            bool(cb.get("initial_show_log_history", True)))
        # PAD-2291: jobs nobody is watching
        self.keep_awake_var = self.var("keep_awake", "bool", bool(cb.get("initial_keep_awake", True)))
        self.job_notice_var = self.var("job_notice", "bool", bool(cb.get("initial_job_notice", True)))
        # PAD-325: with the Machine screen previewed, a picture whose colour switch is off
        # shows its own colours in Scenes instead of passing through the machine screen
        self.scenes_own_colours_var = self.var(
            "scenes_own_colours", "bool",
            bool(cb.get("initial_scenes_own_colours", False)))
        # PAD-844: an AI agent may drive the app through its MCP server
        self.agent_access_var = self.var(
            "agent_access", "bool",
            bool(cb.get("initial_agent_access", False)))
        # PAD-1514: Explorer opens card images on PAD's write dialog
        self.card_images_var = self.var(
            "card_images", "bool",
            bool(cb.get("initial_card_images", False)))
        self._update_check_busy = False
        self._update_available = None       # (version, url, installer|None)
        self._update_stage = None           # None | "downloading" | "ready"
        self._update_pct = None
        self._update_banner_url = None
        self._update_banner_dismissed = None
        self._update_banner_shown = False
        self._download = None               # the download window's state
        self._stale_token = 0
        self._stale_dismissed = None        # (folder, text) this session
        self._stale_shown = None
        self._assets_hooked = False
        self._log_seeded = False
        self._projects_init()
        self._cmp_init()
        self._disk_init()
        self._reset_init()
        self._tm_init()
        self._team_init()
        self._service_init()
        self._machines_init()
        self._audits_init()
        self._gs_init()
        self._games_init()
        self.set(update_state="", download=None, log_seed=None,
                 disk_badge="", picker=self._picker_cards(),
                 prereq_hints={}, platform=sys.platform,
                 voice_choices=[{"value": v, "label": label}
                                for v, label in VOICE_QUALITY_CHOICES])
        self._install_actions()
        self._publish_disclaimer()
        # App sets the window's theme after the services are built, so
        # the first-run theme is decided once it has (see _first_run_theme)
        if not (getattr(self.app, "_settings", None) or {}).get("theme"):
            self.ctx.loop.post(self._first_run_theme)
        # Re-check / Install Missing on every desktop.  macOS used to hide
        # both, back when nothing on a Mac was probed for real; now a Mac's
        # host tools are (Barrels of Fun's gpg, PAD-220) and Install Missing
        # installs them with Homebrew or MacPorts (core.mac_install).
        # (no "Not administrator" chip any more: PAD starts unelevated on
        # purpose since PAD-1563, and a job that needs it asks for it)
        self.ctx.store.set("shell", prereq_buttons=True, help_items=[])
        self.publish_settings_items()
        # PAD-754: the paw chip's total, from the cache at once and the
        # service in the background
        self._donations_init()
        # PAD-780: the Report a problem window's memory and state
        self._report_init()
        if sys.platform == "win32":
            try:
                # the badge, after the automatic clean-up's first look
                # (PAD-613), which re-arms itself every half hour
                self.ctx.loop.after(1500, self._keeper_tick)
                # PAD-1600: the give-back while the app stays open
                self.ctx.loop.after(60 * 1000, self._giveback_tick)
            except Exception:                           # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # plumbing into the window (its menus, banners and tab changes)
    # ------------------------------------------------------------------
    def _install_actions(self):
        win = self.window
        acts = dict(getattr(type(win), "settings_actions", {}) or {})
        for aid, fn in self._settings_action_table().items():
            acts[aid] = (lambda f: (lambda _win, *a: f(*a)))(fn)
        win.settings_actions = acts
        handlers = dict(getattr(type(win), "banner_handlers", {}) or {})
        handlers["update"] = lambda _win, action: self._update_banner_action(
            action)
        handlers["stale_source"] = (
            lambda _win, action: self._stale_banner_action(action))
        handlers["report_answer"] = (
            lambda _win, action: self._report_banner_action(action))
        win.banner_handlers = handlers

    def _settings_action_table(self):
        return {
            "install_update": self._install_update_clicked,
            "download_update": self._open_update_url,
            "check_updates": self._handle_check_updates,
            "update_interval": self._pick_update_interval,
            "old_versions": self._pick_old_versions,
            "toggle_update_auto_download": self._toggle_update_auto_download,
            "autosave_interval": self._pick_autosave_interval,
            "disk_space": lambda: self._open_dialog("disk_space"),
            "log_history": self._open_log_history,
            "open_log_file": self._open_log_history,
            "project_log": self._open_project_log,
            "toggle_log_history": self._toggle_log_history,
            "toggle_scenes_own_colours": self._toggle_scenes_own_colours,
            "toggle_agent_access": self._toggle_agent_access,
            "toggle_agent_panel": self._toggle_agent_panel,
            "toggle_agent_allow_all": self._toggle_agent_allow_all,
            "toggle_card_images": self._toggle_card_images,
            "card_tip_on": self._card_tip_on,
            "card_tip_off": self._card_tip_off,
            "toggle_keep_awake": lambda: self._toggle_job(self.keep_awake_var, "on_keep_awake_change"),
            "toggle_job_notice": lambda: self._toggle_job(self.job_notice_var, "on_job_notice_change"),
            "toggle_disk_warning": self._toggle_disk_warning,
            "agent_setup": self._show_agent_setup,
            "voice_quality": self._pick_voice_quality,
            "clear_voice_models": self._clear_voice_models,
            "kept_jjp_games": self._delete_kept_jjp_games,
            "recheck_prereqs": self._recheck_prereqs,
            "install_prereqs": self.install_prereqs,
            "preview_features": lambda: self._open_dialog("preview_features"),
            "donations": lambda: self._open_dialog("donations"),
            "discord": self.open_discord,
            "report_problem": lambda: self._open_dialog("report"),
            "view_disclaimer": lambda: self._open_dialog("disclaimer"),
            "tips": lambda: self._open_dialog("tips"),
            "getting_started": self.getting_started_open,
            "change_history": self.change_history,
        }

    def _first_run_theme(self):
        """MainWindow: ``initial_theme or detect_system_theme()``.  With no
        theme in settings.json (a first run) the OS's light/dark choice is
        taken, and App._save_settings persists it with the next save, as
        Tk's did.  A concrete "dark"/"light" is stored, never "system", so
        the Tk build (PAD_UI=tk) can still read the file."""
        if (getattr(self.app, "_settings", None) or {}).get("theme"):
            return
        try:
            from pinball_decryptor.webui.theme import detect_system_theme
            theme = detect_system_theme()
        except Exception:                               # noqa: BLE001
            theme = "system"            # the page follows the OS itself
        if theme not in ("dark", "light", "system"):
            return
        self.window._current_theme = theme
        self.ctx.store.set("shell", theme=theme)

    def _toggle_disk_warning(self):
        from ...core import disk_warning
        return self.disk_warn_set(on=not disk_warning.enabled())

    def _open_dialog(self, name, **props):
        self.ctx.bus.publish("open_dialog", name=name, props=props)
        return True

    def _var_or_none(self, name):
        svc = (self.window.__dict__.get("_exports") or {}).get(name)
        if svc is None or svc is self:
            return None
        return getattr(svc, name, None)

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        hints = {}
        for p in getattr(mfr, "prerequisites", ()) or ():
            hints[p.name] = getattr(p, "install_hint", "") or ""
        self.set(prereq_hints=hints)
        if not self._log_seeded:
            self._log_seeded = True
            self._seed_log_history()
        self._hook_assets_folder()
        self.publish_settings_items()

    def on_running(self, running, mode):
        self.publish_settings_items()
        self._card_tip_run(running)

    def on_tab_changed(self, ns):
        svc = self.window.service(ns) if ns else None
        key = svc.key if svc is not None else ""
        self._refresh_stale_source_banner(on_asset_tab=key in ASSET_TAB_KEYS)

    def _hook_assets_folder(self):
        """The project folder field (write_assets_var) drives the per-project
        log mirror and the top bar's project chip, as its Tk traces did."""
        if self._assets_hooked:
            return
        var = self._var_or_none("write_assets_var")
        if var is None:
            return
        self._assets_hooked = True
        var.trace_add("write", lambda *_a: self._on_assets_folder())
        self._follow_project_log()

    def _on_assets_folder(self):
        self._follow_project_log()
        fn = getattr(self.app, "_publish_project", None)
        if fn is not None:
            try:
                fn()
            except Exception:                           # noqa: BLE001
                log.exception("publish project")

    def _follow_project_log(self):
        """MainWindow._follow_project_log: mirror the log into the project
        folder now being worked on."""
        if os.environ.get("PAD_UI_NO_RIG") and not os.environ.get(
                "PAD_UI_PROJECT_LOG"):
            # captures and tests (scripts/webui_shot.py, the harness) run
            # against a COPY of settings.json that names real project
            # folders: never write their logs/project.log
            return
        var = self._var_or_none("write_assets_var")
        folder = (var.get() if var is not None else "") or ""
        try:
            if session_log.set_project(folder.strip(), version=__version__):
                if session_log.active_project():
                    self.window.append_log(
                        "Log for this project is also being written to %s"
                        % os.path.normpath(session_log.project_log_path()),
                        "info")
        except Exception:                               # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # the gear menu
    # ------------------------------------------------------------------
    def publish_settings_items(self):
        """The gear menu: an item with ``submenu`` is a cascade.  The page
        puts its own Appearance, Language and Zoom cascades after the
        leading update entry, and its game last.  Every row has an
        ``icon`` (core/ui.js names them, PAD-2541).  Grouped and re-ordered in PAD-844 (it had
        grown a row at a time from Tk's)."""
        items = []
        if self._update_available:
            version, _url, installer = self._update_available
            if self._update_stage == "downloading":
                items.append({"id": "install_update", "icon": "download", "dot": True,
                              "disabled": True,
                              "label": "Downloading update v%s…%s" % (
                                  version, self._pct_text())})
            elif self._update_stage == "installing":
                items.append({"id": "install_update", "icon": "download", "dot": True,
                              "disabled": True,
                              "label": "Installing update v%s…" % version})
            elif self._update_stage == "ready":
                items.append({"id": "install_update", "icon": "download", "dot": True,
                              "label": "Restart to update to v%s" % version})
            elif installer and self.window.cb.get("on_install_update"):
                items.append({"id": "install_update", "icon": "download", "dot": True,
                              "label": "%s v%s…" % (
                                  update_action_verb(installer), version)})
            else:
                items.append({"id": "download_update", "icon": "download", "dot": True,
                              "label": "Download update v%s…" % version})
            items.append({"sep": True})
        # PAD-844: one rule for the whole menu - the top level only opens
        # things (a window, or a submenu ▸); every choice and on/off switch
        # sits in a submenu, where the check column lines its rows up.
        # Groups: how the app looks (the page's Appearance / Language / Zoom,
        # above these), how it runs, upkeep, then help and the rest.
        cur = self._int(self.update_interval_var.get())
        updates = [
            {"id": "check_updates", "icon": "refresh",
             "label": ("Checking for updates…" if self._update_check_busy
                       else "Check for updates now"),
             "disabled": self._update_check_busy},
            {"header": "Check automatically"}] + [
            {"id": "update_interval", "args": [hours], "label": label,
             "icon": "clock" if hours else "play",
             "checked": cur == hours, "radio": True}
            for hours, label in UPDATE_INTERVAL_CHOICES]
        updates += [{"sep": True},
                    {"id": "toggle_update_auto_download", "icon": "download",
                     "label": "Download and install updates in the "
                              "background",
                     "checked": bool(self.update_auto_download_var.get()),
                     "title": AUTO_DOWNLOAD_TIP}]
        if running_appimage():
            # PAD-937: only an AppImage keeps its old versions (Windows and
            # macOS install over the top), so only an AppImage asks
            keep = normalize_old_versions(self.old_versions_var.get())
            updates += [{"header": "Old versions"}] + [
                {"id": "old_versions", "icon": "file", "args": [k], "label": label,
                 "checked": keep == k, "radio": True,
                 "title": OLD_VERSIONS_TIP}
                for k, label in OLD_VERSIONS_CHOICES]
        items.append({"label": "Updates", "icon": "refresh", "submenu": updates})
        cur = self._int(self.autosave_interval_var.get())
        items.append({"label": "Save automatically", "icon": "save", "submenu": [
            {"id": "autosave_interval", "args": [minutes], "label": label,
             "icon": "clock" if minutes else "ban",
             "checked": cur == minutes, "radio": True, "title": AUTOSAVE_TIP}
            for minutes, label in AUTOSAVE_INTERVAL_CHOICES]})
        items.append({"label": "Jobs", "icon": "list", "submenu": [
            {"id": "toggle_keep_awake", "icon": "sun", "label": "Keep the computer awake while a job runs",
             "checked": bool(self.keep_awake_var.get()), "title": KEEP_AWAKE_TIP},
            {"id": "toggle_job_notice", "icon": "bell", "label": "Notice when a job finishes",
             "checked": bool(self.job_notice_var.get()), "title": JOB_NOTICE_TIP}]})
        items.append({"label": "Logs", "icon": "log", "submenu": [
            {"id": "log_history", "icon": "log", "label": "View log history…"},
            {"id": "project_log", "icon": "folder", "label": "View this project's log…"},
            {"sep": True},
            {"id": "toggle_log_history", "icon": "clock",
             "label": "Show previous sessions in the log",
             "checked": bool(self.show_log_history_var.get())}]})
        items.append({"label": "AI agents", "icon": "robot", "submenu": [
            {"id": "toggle_agent_access", "icon": "robot",
             "label": "Let AI agents control PAD",
             "checked": bool(self.agent_access_var.get()),
             "title": AGENT_ACCESS_TIP},
            {"id": "toggle_agent_panel", "icon": "robot", "label": "Agent panel",
             "checked": self._agent_panel_on(), "title": AGENT_PANEL_TIP},
            {"id": "toggle_agent_allow_all", "icon": "warn", "label": "Always allow everything",
             "checked": self._agent_allow_all(),
             "title": "Agents in the agent panel run commands and change files on this PC without asking you first. "
                      "Off by default."},
            {"id": "agent_setup", "icon": "link", "label": "Connect an agent…",
             "title": "Sets up an AI agent on this PC to use PAD for you, step by step."}]})
        if sys.platform == "win32":
            from .. import open_image
            installed = open_image.install_dir() is not None
            items.append({"label": "Card images", "icon": "sd", "submenu": [
                {"id": "toggle_card_images", "icon": "sd",
                 "label": "Open card images with PAD",
                 "checked": bool(self.card_images_var.get()),
                 "disabled": not installed,
                 "title": (CARD_IMAGES_TIP if installed else
                           "Only the installed app sets this up.")}]})
        items.append({"sep": True})
        if sys.platform == "win32":
            label = "Manage disk space…"
            if self.disk_badge_suffix:
                # PAD-2229: the row's amber dot (the gear's) says it needs a
                # look, so the label keeps only the amount, not the ⚠
                label += "   %s" % self.disk_badge_suffix.replace("⚠ ", "", 1)
            items.append({"id": "disk_space", "icon": "disk", "label": label,
                          "warn": bool(self.disk_badge_suffix)})
            # DragonRR (2026-12-05): "In the settings panel - let the user
            # turn this warning off ... choose the warning steps"
            from ...core import disk_warning
            items.append({"label": "Disk space warning", "icon": "warn", "submenu": [
                {"id": "toggle_disk_warning", "icon": "bell",
                 "label": "Warn when PAD uses a lot of disk space",
                 "checked": disk_warning.enabled(),
                 "title": DISK_WARNING_TIP % disk_warning.step_gb()},
                {"id": "disk_space", "icon": "disk",
                 "label": "Warn every %d GiB…" % disk_warning.step_gb(),
                 "title": "Change the step in Manage disk space."}]})
        if sys.platform == "darwin":
            # PAD-2452: they sit inside Docker's own disk, where Finder does
            # not show them
            items.append({"id": "kept_jjp_games", "icon": "trash",
                          "label": "Delete kept Jersey Jack games…",
                          "needs_idle": True, "title": KEPT_JJP_TIP})
        # the cascade's LABEL is the live prerequisite summary, so the state
        # shows without opening it (the page counts shell.prereqs, which
        # the probes fill in)
        prereq = [{"id": "recheck_prereqs", "icon": "refresh",
                   "label": "Re-check prerequisites",
                   "needs_prereqs": True}]
        if sys.platform != "darwin":
            prereq.append({"id": "install_prereqs", "icon": "wrench",
                           "label": "Install / repair prerequisites…",
                           "label_missing": "Install missing prerequisites…"})
        items.append({"label": "Prerequisites", "icon": "wrench", "prereq_summary": True,
                      "submenu": prereq})
        # the quality itself is picked beside Auto-name call-outs on the
        # Extract tab (PAD-460); clearing the downloads stays a setting
        items.append({"id": "clear_voice_models", "icon": "mic",
                      "label": "Clear downloaded voice models…",
                      "needs_idle": True})
        items.append({"sep": True})
        from ...core import preview
        if preview.FEATURES:
            # only while a version has a preview to unlock (none since PAD-763)
            items.append({"id": "preview_features", "icon": "star",
                          "label": "Preview features…"})
        items.append({"id": "getting_started", "icon": "play", "label": "Getting started…"})
        items.append({"id": "discord", "icon": "discord", "label": "Join our Discord"})
        items.append({"id": "donations", "icon": "paw", "label": "Animal shelters…"})
        items.append({"id": "report_problem", "icon": "flag", "label": "Report a problem…"})
        items.append({"id": "view_disclaimer", "icon": "info", "label": "View disclaimer…"})
        self.ctx.store.set("shell", settings_items=items,
                           gear_dots={"update": bool(self._update_available),
                                      "warn": bool(self.disk_badge_suffix)})

    @staticmethod
    def _int(v, default=0):
        try:
            return int(v)
        except (TypeError, ValueError):
            return default

    def _pick_update_interval(self, hours):
        hours = normalize_update_interval(hours)
        self.update_interval_var.set(hours)
        fn = self.window.cb.get("on_update_interval_change")
        if fn is not None:
            fn(self.update_interval_var.get())
        self.publish_settings_items()
        return True

    def _toggle_update_auto_download(self):
        """⚙ Updates > Download updates in the background (PAD-1024)."""
        on = not bool(self.update_auto_download_var.get())
        self.update_auto_download_var.set(on)
        fn = self.window.cb.get("on_update_auto_download_change")
        if fn is not None:
            fn(on)
        self.publish_settings_items()
        return True

    def _pick_old_versions(self, keep):
        keep = normalize_old_versions(keep)
        self.old_versions_var.set(keep)
        fn = self.window.cb.get("on_old_versions_change")
        if fn is not None:
            fn(self.old_versions_var.get())
        self.publish_settings_items()
        return True

    def _pick_autosave_interval(self, minutes):
        minutes = normalize_autosave_interval(minutes)
        self.autosave_interval_var.set(minutes)
        fn = self.window.cb.get("on_autosave_interval_change")
        if fn is not None:
            fn(self.autosave_interval_var.get())
        self.publish_settings_items()
        return True

    def _pick_voice_quality(self, value):
        if value not in {v for v, _ in VOICE_QUALITY_CHOICES}:
            return False
        self.voice_quality_var.set(value)
        fn = self.window.cb.get("on_voice_quality_change")
        if fn is not None:
            fn(self.voice_quality_var.get())
        self.publish_settings_items()
        return True

    def _clear_voice_models(self):
        """⚙ → Voice recognition quality → Clear downloaded voice models."""
        mb = compat.messagebox
        if self.window._is_running():
            return False
        if not mb.askyesno(
                "Clear Downloaded Voice Models",
                "Delete all downloaded voice-recognition models?\n\n"
                "The next Auto-name call-outs run downloads its model "
                "again. This is the fix when a damaged download keeps "
                "failing with a \"model.bin\" error."):
            return False
        from ...core.transcribe import clear_whisper_cache
        try:
            n, freed = clear_whisper_cache()
        except Exception as e:                          # noqa: BLE001
            mb.showerror("Clear Downloaded Voice Models",
                         f"Could not clear the voice-model cache:\n{e}")
            return False
        if n:
            mbytes = freed / 1e6
            size = ("%.1f GB" % (mbytes / 1000.0)) if mbytes >= 1000 else (
                "%.0f MB" % mbytes)
            mb.showinfo(
                "Clear Downloaded Voice Models",
                f"Removed {n} cached model folder(s), freeing {size}.\n\n"
                f"The model re-downloads on the next Auto-name "
                f"call-outs run.")
        else:
            mb.showinfo("Clear Downloaded Voice Models",
                        "No downloaded voice models found.")
        return True

    def _delete_kept_jjp_games(self):
        """⚙ → Delete kept Jersey Jack games (a Mac only, PAD-2452)."""
        if self.window._is_running():
            return False
        # Docker can take a while to answer, so not on the menu's thread
        threading.Thread(target=self._kept_jjp_games_work, name="pad-kept-jjp", daemon=True).start()
        return True

    def _kept_jjp_games_work(self):
        mb, title = compat.messagebox, "Delete Kept Jersey Jack Games"
        from ...plugins.jjp.executor import CommandError, DockerExecutor
        docker = DockerExecutor()
        try:
            size = docker.kept_games_bytes()
            if size is None:
                mb.showinfo(title, "No Jersey Jack games are kept.")
                return
            if not mb.askyesno(
                    title,
                    "Delete the unpacked Jersey Jack games and free %.1f GB?\n\n"
                    "Your projects and builds stay as they are. The next build "
                    "of each game takes longer, because it unpacks the game "
                    "again." % (size / 1e9)):
                return
            if self.window._is_running():
                mb.showinfo(title, "A job has started, so nothing was deleted. Try again when it ends.")
                return
            docker.delete_kept_games()
        except (CommandError, OSError, ValueError) as e:
            log.warning("kept Jersey Jack games: %s", e)
            mb.showerror(title, "Docker did not answer, so nothing was deleted. "
                                "Start Docker Desktop and try again.")
            return
        mb.showinfo(title, "The kept Jersey Jack games are deleted.")

    def _recheck_prereqs(self):
        fn = self.window.cb.get("on_recheck_prereqs")
        if fn is not None:
            fn()
        return True

    @rpc
    def install_prereqs(self):
        """Install Missing / Install / repair prerequisites….  The run
        logic's boxes are the page's (app.messagebox is compat's)."""
        fn = self.window.cb.get("on_install_prereqs")
        if fn is None:
            return False
        fn()
        return True

    # ------------------------------------------------------------------
    # logs
    # ------------------------------------------------------------------
    def _open_log_history(self):
        session_log.flush()                     # the lines handed to the log writer so far are in it
        path = session_log.log_path()
        if not os.path.isfile(path):
            compat.messagebox.showinfo(
                "Log history",
                "No log history yet — it starts collecting from now on.\n\n"
                "Everything the log pane shows is also saved to:\n%s" % path)
            return False
        from ..shellx_common import open_in_text_viewer
        open_in_text_viewer(path)
        return True

    def _open_project_log(self):
        session_log.flush()
        path = session_log.project_log_path()
        mb = compat.messagebox
        if not path:
            mb.showinfo(
                "This project's log",
                "No project folder is open, so there is no per-project log "
                "yet.\n\nPick a project folder and everything from then on is "
                "written to a logs folder inside it as well as to the shared "
                "history.")
            return False
        if not os.path.isfile(path):
            mb.showinfo(
                "This project's log",
                "Nothing has been logged for this project yet — it starts "
                "collecting from now on.\n\nIt will be written to:\n%s" % path)
            return False
        from ..shellx_common import open_in_text_viewer
        open_in_text_viewer(path)
        return True

    def _seed_log_history(self):
        """MainWindow._seed_log_history: the previous sessions, dimmed above
        a cut line (the page draws them; this reads them)."""
        if not self.show_log_history_var.get():
            self.set(log_seed=None)
            return
        try:
            lines = session_log.previous_tail(max_lines=LOG_SEED_LINES)
        except Exception:                               # noqa: BLE001
            lines = []
        if not lines:
            self.set(log_seed=None)
            return
        truncated = len(lines) >= LOG_SEED_LINES
        cut = ("──────────── earlier sessions above · this session below "
               "────────────")
        if truncated:
            cut = ("──────────── earlier sessions above (last %d lines — "
                   "full history in the log file) · this session below "
                   "────────────" % LOG_SEED_LINES)
        self.set(log_seed={"lines": lines, "cut": cut})

    def _toggle_job(self, var, change):
        """⚙ → Jobs (PAD-2291)."""
        on = not bool(var.get())
        var.set(on)
        fn = self.window.cb.get(change)
        if fn is not None:
            fn(on)
        self.publish_settings_items()
        return True

    @rpc
    def window_focus(self, on):
        """The page got or lost the keyboard: how macOS and Linux tell whether anyone is looking (PAD-2291)."""
        jobs = getattr(self.app, "jobs", None)
        if jobs is not None:
            jobs.page_in_front = bool(on)
        return True

    def _toggle_card_images(self):
        """⚙ → Card images → Open card images with PAD (PAD-1514): Explorer
        opens a .raw on its write dialog, and every .raw / .img / .iso has
        "Write to a card with PAD" on its right-click menu.  PAD-1522: a
        .raw / .img also has "Compact with PAD" there, and a compact .raw
        its own icon.  Off takes all of it away."""
        from .. import open_image
        on = not bool(self.card_images_var.get())
        self.card_images_var.set(on)
        fn = self.window.cb.get("on_card_images_change")
        if fn is not None:
            fn(on)
        self.publish_settings_items()
        if not on:
            with self._card_images_lock:
                open_image.unregister_association()
            self._card_tip_set("")
            self.log("Card images no longer open with PAD from Explorer.",
                     "info")
            return True
        self._card_tip_set("busy")

        def _asking():
            self._card_tip_set("asking")
            self.log("Card images: Windows is asking which app opens .raw "
                     "files. Pick Pinball Asset Decryptor, then Always.",
                     "info")

        # off the app's loop: adding the menu to Windows takes a few seconds,
        # and a card being written must not stop showing it (PAD-2347)
        def _set_up():
            try:
                with self._card_images_lock:
                    if not self.card_images_var.get():
                        return                  # unticked again meanwhile
                    open_image.register_association(take_raw=True)
                if not open_image.raw_is_pads():
                    # another app also opens .raw, so Windows wants the
                    # user's own click once: bring its question up here, from
                    # the switch (PAD-1518)
                    self.ctx.loop.post(_asking)
                    open_image.ask_windows(".raw")
            except Exception:                   # noqa: BLE001
                log.exception("card images: set up")
            self.ctx.loop.post(self._card_images_result)
        threading.Thread(target=_set_up, name="pad-shellx-openwith",
                         daemon=True).start()
        return True

    def _card_images_result(self):
        from .. import open_image
        if not self.card_images_var.get():
            return True                         # unticked again meanwhile
        self._card_tip_set("on")
        other = open_image.raw_chosen_elsewhere()
        if not other and not open_image.raw_is_pads():
            self.log("Card images: Windows has no app chosen for .raw files "
                     "yet. Double-click one and pick Pinball Asset Decryptor "
                     "> Always, or untick and tick this switch to be asked "
                     "again. Right-click > Write to a card with PAD works "
                     "either way.", "warning")
        elif other:
            self.log("Card images: .raw files still open with %s. To change "
                     "it, untick and tick this switch and pick Pinball "
                     "Asset Decryptor > Always when Windows asks. "
                     "Right-click > Write to a card with PAD works either "
                     "way." % other, "warning")
        else:
            self.log("Card images open with PAD: double-click a .raw, or "
                     "right-click a .raw, .img or .iso > Write to a card "
                     "with PAD. Right-click a .raw or .img > Compact with "
                     "PAD stores it compact where it is; a compact .raw "
                     "has a green badge on its icon.", "info")
        return True

    def _toggle_agent_access(self):
        """⚙ → Let AI agents control PAD (PAD-844).  Switched on, the window that connects an agent opens."""
        on = not bool(self.agent_access_var.get())
        self._set_agent_access(on)
        return self._show_agent_setup() if on else True

    def _agent_panel_on(self):
        panel = self.window.service("agentpanel")
        return bool(panel is not None and panel.get("enabled"))

    def _toggle_agent_panel(self):
        """⚙ → AI agents → Agent panel (PAD-2632, ``agent_panel.py``)."""
        panel = self.window.service("agentpanel")
        if panel is None:
            return False
        panel.set_enabled(not self._agent_panel_on())
        self.publish_settings_items()
        return True

    def _agent_allow_all(self):
        panel = self.window.service("agentpanel")
        return bool(panel is not None and panel.get("allow_all"))

    def _toggle_agent_allow_all(self):
        """⚙ → AI agents → Always allow everything (PAD-2752). An agent can press this too, so it only ever turns it
        off; the page's dialog turns it on, by a call agents are refused."""
        if self._agent_allow_all():
            return self.window.service("agentpanel").allow_all(False)
        self._open_dialog("agent_allow_all")
        return True

    def _set_agent_access(self, on):
        """Publish or take away the link an MCP server reaches the app by."""
        from .. import agent_link
        self.agent_access_var.set(on)
        fn = self.window.cb.get("on_agent_access_change")
        if fn is not None:
            fn(on)
        self.publish_settings_items()
        path = agent_link.set_enabled(self.ctx, on, __version__)
        panel = self.window.service("agentpanel")
        if panel is not None:
            panel.access_changed(on)
        if not on:
            self.log("AI agents can no longer control PAD.", "info")
        elif path is None:
            self.log("AI agents: the link file could not be written; see "
                     "the log history.", "warning")
        else:
            self.log("AI agents can control PAD while it is open (link: %s)."
                     % path, "info")

    def _show_agent_setup(self):
        """⚙ → AI agents → Connect an agent… (PAD-2625, ``shellx_agent.py``)."""
        return self._open_dialog("agent_setup")

    def _toggle_scenes_own_colours(self):
        on = not bool(self.scenes_own_colours_var.get())
        self.scenes_own_colours_var.set(on)
        fn = self.window.cb.get("on_scenes_own_colours_change")
        if fn is not None:
            fn(on)
        self.publish_settings_items()
        for ns, name in (("text", "scenes_pictures_changed"), ("video", "publish_look")):
            try:
                redraw = getattr(self.window.service(ns), name, None)
                if redraw is not None:
                    redraw()
            except Exception:                           # noqa: BLE001
                log.exception("%s redraw", ns)
        return True

    def _toggle_log_history(self):
        show = not bool(self.show_log_history_var.get())
        self.show_log_history_var.set(show)
        if show:
            self._seed_log_history()
        else:
            self.set(log_seed=None)
        fn = self.window.cb.get("on_show_log_history_change")
        if fn is not None:
            fn(show)
        self.publish_settings_items()
        return True

    @rpc
    def save_log(self, text):
        """The log's Save As…: the text the pane shows, to a .txt."""
        path = compat.filedialog.asksaveasfilename(
            title="Save log as…", defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text or "")
        except OSError as exc:
            compat.messagebox.showerror("Save log",
                                        "Couldn't save the log:\n%s" % exc)
            return False
        return True

    # ------------------------------------------------------------------
    # updates
    # ------------------------------------------------------------------
    def set_update_check_running(self, running):
        self._update_check_busy = bool(running)
        self.publish_settings_items()

    def _handle_check_updates(self):
        if self._update_check_busy:
            return False
        fn = self.window.cb.get("on_check_updates")
        if fn is not None:
            fn()
        return True

    def show_up_to_date_toast(self):
        self.set(update_state="latest")
        compat.messagebox.showinfo(
            "Up to date", f"You're on the latest version (v{__version__}).")

    def _pct_text(self):
        return (" %d%%" % self._update_pct
                if self._update_pct is not None else "")

    def show_update_banner(self, version, url, installer=None, stage=None,
                           pct=None, pending=None):
        """MainWindow.show_update_banner: the blue banner, the gear's dot and
        its menu entry.  A version already dismissed this session does not
        re-open the banner; a newer one does.

        ``stage`` (PAD-1024) is where the background update is: ``None``
        when there is none (the update waits for Install update),
        ``"downloading"`` with its ``pct`` while it runs, ``"installing"``
        while the new version is installed beside this one, and ``"ready"``
        once it is all done, when the one button left is Restart to
        update.

        ``pending`` is a restart the user already asked for, waiting on a
        newer release (``{"version", "publishing"}``): the banner says PAD
        restarts by itself and offers Don't restart."""
        self._update_banner_url = url
        muted = (version == self._update_banner_dismissed
                 and not self._update_banner_shown)
        can_auto = bool(installer and self.window.cb.get("on_install_update"))
        if not can_auto:
            stage = None
        self._update_stage = stage
        self._update_pct = (pct if stage in ("downloading", "installing")
                            else None)
        self._update_available = (version, url,
                                  installer if can_auto else None)
        verb = update_action_verb(installer) if can_auto else ""
        if stage == "downloading":
            label = "Downloading v%s…%s" % (version, self._pct_text())
            tip = ("Pinball Asset Decryptor v%s is downloading in the "
                   "background — you're on v%s." % (version, __version__))
        elif stage == "installing":
            label = "Installing v%s…%s" % (version, self._pct_text())
            tip = ("Pinball Asset Decryptor v%s is installing in the "
                   "background — you're on v%s." % (version, __version__))
        elif stage == "ready":
            label = "Restart to update"
            tip = ("Pinball Asset Decryptor v%s is downloaded — restart to "
                   "update from v%s." % (version, __version__))
        else:
            label = (("%s v%s" % (verb, version)) if can_auto
                     else "v%s available" % version)
            tip = ("Pinball Asset Decryptor v%s is available — you're on "
                   "v%s." % (version, __version__))
        self.ctx.store.set("shell", update={
            "available": True, "version": version, "label": label,
            "tip": tip, "stage": stage or ""})
        self.set(update_state="available")
        self.publish_settings_items()
        if muted and not pending:
            return
        not_now = {"id": "not_now", "label": "Don't restart"}
        if pending and pending.get("publishing") and stage == "ready":
            text = ("Pinball Asset Decryptor v%s was just released and is "
                    "still being published — PAD restarts into it as soon "
                    "as it's ready." % pending.get("version"))
            actions = [{"id": "restart_now",
                        "label": "Restart with v%s now" % version}, not_now]
        elif pending and stage in ("downloading", "installing"):
            text = ("Pinball Asset Decryptor v%s is %s in the background%s "
                    "— PAD restarts into it by itself when it's ready."
                    % (version, stage,
                       " (%d%%)" % pct if pct is not None else ""))
            actions = [not_now]
        elif stage == "downloading":
            text = ("Pinball Asset Decryptor v%s is downloading in the "
                    "background%s — you're on v%s. Keep working; it will be "
                    "ready to install in a moment."
                    % (version, " (%d%%)" % pct if pct is not None else "",
                       __version__))
            actions = [{"id": "notes", "label": "Release notes"}]
        elif stage == "installing":
            text = ("Pinball Asset Decryptor v%s is installing in the "
                    "background%s — you're on v%s. Keep working; Restart to "
                    "update appears when it's done."
                    % (version, " (%d%%)" % pct if pct is not None else "",
                       __version__))
            actions = [{"id": "notes", "label": "Release notes"}]
        elif stage == "ready":
            text = ("Pinball Asset Decryptor v%s is ready — restart to "
                    "update. You're on v%s." % (version, __version__))
            actions = [{"id": "install", "label": "Restart to update",
                        "primary": True},
                       {"id": "notes", "label": "Release notes"}]
        elif can_auto:
            text = ("Pinball Asset Decryptor v%s is available — you're on "
                    "v%s." % (version, __version__))
            actions = [{"id": "install", "label": verb, "primary": True},
                       {"id": "notes", "label": "Release notes"}]
        else:
            text = ("Pinball Asset Decryptor v%s is available — you're on "
                    "v%s." % (version, __version__))
            actions = [{"id": "notes", "label": "Download", "primary": True}]
        banner = {"kind": "info", "icon": "bolt", "text": text,
                  "actions": actions, "dismiss": True}
        if stage in ("downloading", "installing"):
            # PAD-1029: a bar while it works - the percent when there is
            # one, a spinner until the first one comes in
            banner["progress"] = (self._update_pct
                                  if self._update_pct is not None else -1)
        self.window.set_banner("update", banner)
        self._update_banner_shown = True

    def _update_banner_action(self, action):
        if action == "install":
            return self._install_update_clicked()
        if action in ("not_now", "restart_now"):
            fn = self.window.cb.get("on_update_" + action)
            if fn is not None:
                fn()
            return True
        if action == "notes":
            return self._open_update_url()
        if action == "dismiss":
            if self._update_available:
                self._update_banner_dismissed = self._update_available[0]
            self._update_banner_shown = False
            self.window.set_banner("update", None)
        return True

    def _install_update_clicked(self):
        """Banner / gear / top-bar chip "Install update"; with no installer
        for this platform it opens the release page instead."""
        if not self._update_available:
            return False
        version, url, installer = self._update_available
        if self._update_stage in ("downloading", "installing"):
            return True        # nothing to press yet; the banner says so
        fn = self.window.cb.get("on_install_update")
        if installer and fn is not None:
            fn(version, installer)
            return True
        return self._open_update_url()

    def _open_update_url(self):
        url = self._update_banner_url or (
            self._update_available[1] if self._update_available else None)
        self.open_link_checked(url, what="the release page")
        return True

    @rpc
    def open_link(self, url):
        """A link line in the log (the update check's "Download: <url>";
        Tk's _write_log_link bound a click to MainWindow.open_link)."""
        if not isinstance(url, str) or not url.strip():
            return False
        self.open_link_checked(url.strip(), what="that link")
        return True

    @rpc
    def open_discord(self):
        """The top bar's Discord button (PAD-815): the PAD server's invite
        in the browser, or on the clipboard when nothing can open it."""
        self.open_link_checked(DISCORD_URL, what="the PAD Discord server")
        return True

    @rpc
    def open_discord_games(self):
        """The Showcase's Open Discord buttons (PAD-2388): the
        custom-code-list channel, in the Discord app when it is installed."""
        path = "channels/%s/%s" % (DISCORD_SERVER_ID, CUSTOM_CODE_CHANNEL_ID)
        url = "https://discord.com/" + path
        self.open_link_checked(
            url, what="the custom-code-list channel",
            opener=lambda desktop: desktop.open_discord(path, url))
        return True

    @rpc
    def open_github(self):
        """The Animal shelters window's Star on GitHub button (PAD-1865):
        PAD's GitHub page, where a star helps other owners find it."""
        self.open_link_checked(GITHUB_URL, what="PAD's GitHub page")
        return True

    def open_link_checked(self, url, what="that link", opener=None):
        """MainWindow.open_link: open *url* in the browser off the loop, and
        when nothing can, put it on the clipboard and say so.  *opener*,
        given core.desktop, opens it some other way."""
        if not url:
            return

        def _work():
            from ...core import desktop
            try:
                ok, err = (opener(desktop) if opener
                           else desktop.open_url(url))
            except Exception as e:                      # noqa: BLE001
                ok, err = False, str(e)
            if not ok:
                self.ctx.loop.post(self._link_failed, url, what, err)

        threading.Thread(target=_work, name="pad-shellx-link",
                         daemon=True).start()

    def _link_failed(self, url, what, err):
        session_log.append("Could not open %s: %s (%s)" % (what, url, err),
                           "warn")
        self.ctx.bus.publish("clipboard", text=url)
        compat.messagebox.showwarning(
            "Couldn't open your browser",
            "Nothing here could open %s.\n\n%s%s\n\n(%s)"
            % (what, url, "\n\nThe link has been copied to your clipboard.",
               err or "no details"))

    def open_update_download_dialog(self, version, on_cancel):
        """The 'Downloading update' window; returns a handle with
        ``set_progress(done, total)`` and ``close()`` (loop-only, like
        Tk's)."""
        st = {"cancelled": False, "on_cancel": on_cancel, "open": True}
        self._download = st
        self.set(download={
            "version": version,
            "text": "Downloading Pinball Asset Decryptor v%s…" % version,
            "detail": "Starting download…", "pct": None,
            "cancelling": False})

        def set_progress(done, total):
            if st["cancelled"] or not st["open"]:
                return
            cur = dict(self.get("download") or {})
            if total and total > 0:
                cur["pct"] = int(done * 100 / total)
                cur["detail"] = "%.0f of %.0f MB" % (done / 1048576,
                                                    total / 1048576)
            else:
                cur["detail"] = "%.0f MB" % (done / 1048576)
            self.set(download=cur)

        def close():
            st["open"] = False
            if self._download is st:
                self._download = None
                self.set(download=None)

        return types.SimpleNamespace(set_progress=set_progress, close=close)

    @rpc
    def download_cancel(self):
        st = self._download
        if st is None or st["cancelled"]:
            return False
        st["cancelled"] = True
        cur = dict(self.get("download") or {})
        cur.update(detail="Canceling…", cancelling=True)
        self.set(download=cur)
        try:
            st["on_cancel"]()
        except Exception:                               # noqa: BLE001
            log.exception("update download cancel")
        return True

    # ------------------------------------------------------------------
    # source image changed (MainWindow._refresh_stale_source_banner)
    # ------------------------------------------------------------------
    def _refresh_stale_source_banner(self, on_asset_tab=True):
        self._stale_token += 1
        if not on_asset_tab:
            if self._stale_shown:
                self.window.set_banner("stale_source", None)
                self._stale_shown = None
            return
        var = self._var_or_none("write_assets_var")
        path = ((var.get() if var is not None else "") or "").strip()
        token = self._stale_token

        def _probe():
            from ...core.extract_source import (stale_dismissed,
                                                stale_source_message)
            stale = None
            if path:
                try:
                    stale = stale_source_message(path)
                except Exception:                       # noqa: BLE001
                    stale = None
            dismissed_on_disk = False
            if stale is not None:
                try:
                    dismissed_on_disk = stale_dismissed(path)
                except Exception:                       # noqa: BLE001
                    dismissed_on_disk = False
            self.ctx.loop.post(self._apply_stale_source_banner, token, path,
                               stale, dismissed_on_disk)

        threading.Thread(target=_probe, name="pad-shellx-stale",
                         daemon=True).start()

    def _apply_stale_source_banner(self, token, path, stale,
                                   dismissed_on_disk):
        if token != self._stale_token:
            return
        if stale is None:
            self._stale_dismissed = None
        show = bool(stale and self._stale_dismissed != (path, stale))
        if show and dismissed_on_disk:
            show = False
        if show:
            self._stale_shown = (path, stale)
            self.window.set_banner("stale_source", {
                "kind": "warn", "text": stale,
                "actions": [{"id": "dismiss_source", "label": "Dismiss",
                             "primary": True}],
                "dismiss": False})
        elif self._stale_shown:
            self._stale_shown = None
            self.window.set_banner("stale_source", None)

    def _stale_banner_action(self, action):
        if action not in ("dismiss_source", "dismiss"):
            return False
        shown = self._stale_shown
        var = self._var_or_none("write_assets_var")
        path = ((var.get() if var is not None else "") or "").strip()
        self._stale_dismissed = (path, shown[1] if shown else "")
        if path:
            try:
                from ...core.extract_source import dismiss_stale_source
                dismiss_stale_source(path)
            except Exception:                           # noqa: BLE001
                pass
        self._stale_shown = None
        self.window.set_banner("stale_source", None)
        return True

    # ------------------------------------------------------------------
    # tips (webui/help_content.py)
    # ------------------------------------------------------------------
    @rpc(loop=False)
    def tips(self, tab_key=None):
        """The ? window's content for *tab_key* (default: the tab showing):
        its own sections, then the General ones, each [title, blocks, anchor]
        (webui/tips_render.py draws the words as blocks, PAD-386)."""
        key = tab_key or self.window.current_tab_key() or "Extract"
        # PAD-458: the words are translated here, a block at a time, before
        # bold and links split them (anchors stay the English headings')
        from ..i18n import translator
        tr = translator(self.ctx.store.get("shell", "lang"))
        try:
            from ..help_content import GENERAL_CONTENT, sections_for
            from ..tips_render import render, slug
            sections = [(tr(t), render(b, tr=tr), slug(t))
                        for t, b in sections_for(key, getattr(self.window, "current_mfr", None))]
            general = [(tr(t), render(b, tr=tr), slug(t)) for t, b in GENERAL_CONTENT]
        except Exception:                               # noqa: BLE001
            log.exception("tips content")
            sections, general = [], []
        tabs = []
        for svc in self.window.tabs:
            if getattr(svc, "_visible", False) and svc.key:
                tabs.append({"key": svc.key, "label": svc.label,
                             "ns": svc.ns})
        return {"tab": key, "title": tr(("Tips — %s" % key) if key else "Tips"),
                "sections": [list(s) for s in sections],
                "general": [list(s) for s in general],
                "tabs": tabs}

    # -- searching the help (PAD-2632): the Tips window, Find anything, and an agent's pad_help
    def _help_sections(self):
        """What the help search looks through: the tips of the tabs on screen, the general ones, the guide pages."""
        from ..i18n import translator
        from ...core import help_search
        from ..help_content import GENERAL_CONTENT, sections_for
        from ..tips_render import plain, render, slug
        lang = self.ctx.store.get("shell", "lang") or "en"
        mfr = getattr(self.window, "current_mfr", None)
        tabs = []
        for svc in self.window.tabs:
            if getattr(svc, "_visible", False) and svc.key and svc.key not in [k for k, _l in tabs]:
                tabs.append((svc.key, svc.label))
        now = (lang, getattr(mfr, "key", ""), getattr(mfr, "current_era", ""), tuple(tabs))
        kept = getattr(self, "_help_kept", None)
        if kept and kept[0] == now and time.monotonic() - kept[1] < 120:
            return kept[2]
        tr = translator(lang)
        out = []
        for key, label, sections in [(k, lb, sections_for(k, mfr)) for k, lb in tabs] + [("", "General", GENERAL_CONTENT)]:
            for title, body in sections:
                text = plain(render(body))
                row = {"key": "tip:%s:%s" % (key, slug(title)), "kind": "tip", "title": title, "place": label, "text": text,
                       "tab": key, "anchor": slug(title), "shown": tr(title), "beside": tr(label)}
                if lang != "en":            # found by the words on screen too
                    row["local"] = plain(render(body, tr=tr))
                    row["text"] = "\n".join([text, tr(title), row["local"]])
                    row["english"] = text
                out.append(row)
        out += help_search.guide_sections()
        self._help_kept = (now, time.monotonic(), out)
        return out

    @rpc(loop=False)
    def help_search(self, query, limit=8):
        """The parts of PAD's help that answer *query*, best first. Needs no AI and no network."""
        from ...core import help_search
        query = str(query or "")[:300]
        out = []
        for s in help_search.search(self._help_sections(), query, max(1, min(int(limit or 8), 30))):
            out.append({"key": s["key"], "kind": s["kind"], "title": s.get("shown") or s["title"],
                        "place": s.get("beside") or s["place"], "tab": s.get("tab", ""), "anchor": s.get("anchor", ""),
                        "text": help_search.snippet(s.get("local") or s["text"], query)})
        return out

    @rpc(loop=False)
    def help_read(self, key):
        """One section of the guide, for the Tips window to show."""
        from ...core import help_search
        from ..getting_started import docs_url
        from ..tips_render import render
        s = next((s for s in help_search.guide_sections() if s["key"] == key), None)
        if s is None:
            return None
        return {"key": key, "title": s["title"], "place": s["place"], "blocks": render(s["text"]),
                "url": docs_url(key.partition(":")[2])}

    def help_for_agent(self, query, limit=5):
        """pad_help: the same search, with each part's words and where the user finds it."""
        from ...core import help_search
        from ..getting_started import docs_url
        query = str(query or "")[:300]
        out = []
        for s in help_search.search(self._help_sections(), query, max(1, min(int(limit or 5), 10))):
            row = {"heading": s["title"], "text": help_search.excerpt(s.get("english") or s["text"], query)}
            if s["kind"] == "guide":
                row.update(where="PAD's guide, page \"%s\"" % s["place"], link=docs_url(s["key"].partition(":")[2]))
            else:
                row["where"] = "Tips in PAD (the ? in the top bar), %s" % (
                    "tab \"%s\"" % s["place"] if s["tab"] else "under General")
            out.append(row)
        if out:
            return {"covered": True, "results": out}
        return {"covered": False, "results": [], "next": "The help has nothing on this. Try once more with other words "
                "for the same thing. If that finds nothing either, tell the user PAD's help does not cover it."}

    # ------------------------------------------------------------------
    # the disclaimer (webui/disclaimer_text.py)
    # ------------------------------------------------------------------
    def _publish_disclaimer(self):
        from ..disclaimer_text import (DISCLAIMER_BODY, DISCLAIMER_HEADER,
                                       DISCLAIMER_TITLE)
        self.ctx.store.set("shell", disclaimer_text=DISCLAIMER_BODY,
                           disclaimer_title=DISCLAIMER_TITLE,
                           disclaimer_header=DISCLAIMER_HEADER)

    # ------------------------------------------------------------------
    # preview features (webui/preview_text.py)
    # ------------------------------------------------------------------
    def _preview_codes(self):
        fn = self.window.cb.get("preview_codes_provider")
        try:
            got = fn() if fn else []
        except Exception:                               # noqa: BLE001
            got = []
        return [c for c in (got or []) if isinstance(c, str)]

    def _set_preview_codes(self, codes):
        from ...core import preview
        fn = self.window.cb.get("on_preview_codes_change")
        if fn is not None:
            fn(list(codes))
        preview.load(codes)
        self.apply_preview_features()

    def apply_preview_features(self):
        """Show or hide what the preview switches gate (the Modes tab, the
        Visual Pinball tab) for the manufacturer on screen."""
        win = self.window
        mfr = win.current_mfr
        if mfr is None:
            return
        on = win.modes_preview_on(mfr)
        gates = win._gate(mfr)
        panel = None
        for svc in win.tabs:
            if svc.key == "Modes":
                svc._visible = bool(on)
                panel = svc
            elif svc.key == "Visual Pinball":
                svc._visible = bool(gates.get(svc.key, False))
        win.refresh_rail()
        win._ensure_visible_selection()
        if on and panel is not None:
            for name in ("refresh", "refresh_stock_modes"):
                fn = getattr(panel, name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:                   # noqa: BLE001
                        pass

    def _preview_rows(self):
        from ...core import preview
        _active, rows = preview.judge(self._preview_codes())
        self._preview_statuses = rows
        return [{"i": i, "lines": list(st.lines),
                 "active": bool(getattr(st, "active", False))}
                for i, st in enumerate(rows)]

    @rpc
    def preview_state(self):
        from ..preview_text import INTRO, TITLE
        return {"title": TITLE, "intro": INTRO, "rows": self._preview_rows(),
                "empty": "No preview features are switched on."}

    @rpc
    def preview_unlock(self, text):
        from ...core import preview
        try:
            codes, grant = preview.add_code(self._preview_codes(), text or "")
        except preview.PreviewCodeError as e:
            return {"ok": False, "message": str(e),
                    "rows": self._preview_rows()}
        self._set_preview_codes(codes)
        return {"ok": True,
                "message": "Unlocked. " + "; ".join(preview.describe(grant))
                + ".", "rows": self._preview_rows()}

    @rpc
    def preview_remove(self, index=None):
        from ...core import preview
        rows = getattr(self, "_preview_statuses", None)
        if rows is None:
            self._preview_rows()
            rows = self._preview_statuses
        if index is None or not 0 <= int(index) < len(rows):
            return {"ok": False,
                    "message": "Pick a code in the list first, then Remove.",
                    "rows": self._preview_rows()}
        st = rows[int(index)]
        self._set_preview_codes(preview.remove_code(self._preview_codes(),
                                                    st.code))
        who = st.grant.name if st.grant else "a code that did not check out"
        return {"ok": True, "message": "Removed the code for %s." % who,
                "rows": self._preview_rows()}

    # ------------------------------------------------------------------
    # the picker's cards (webui/picker_data.py)
    # ------------------------------------------------------------------
    def _picker_cards(self):
        visuals = _visuals()
        cards = []
        for m in self.window.manufacturers:
            v = visuals.get(m.key) or {"color": "", "letter": "?"}
            games = list(getattr(m, "games", ()) or ())
            n_unsup = sum(1 for g in games
                          if not getattr(g, "supported", True))
            exts = list(getattr(getattr(m, "input_spec", None),
                                "extensions", ()) or ())
            ext_text = ", ".join(exts[:3]) + (", …" if len(exts) > 3 else "")
            parts = ["%d game%s" % (len(games), "s" if len(games) != 1
                                    else "")]
            if ext_text:
                parts.append(ext_text)
            if n_unsup:
                parts.append("%d unsupported" % n_unsup)
            badge = (getattr(m, "badge", "") or
                     ("BETA" if getattr(m, "beta", False) else ""))
            peek, tip = _peek_and_tip(m)
            cards.append({
                "key": m.key, "display": m.display,
                "letter": v.get("letter", "?"), "color": v.get("color", ""),
                "badge": badge, "beta": badge == "BETA",
                "stats": "  ·  ".join(parts), "peek": peek, "tip": tip,
                "games": [{"display": g.display,
                           "supported": bool(getattr(g, "supported", True)),
                           "reason": getattr(g, "unsupported_reason", "")
                           or ""} for g in games]})
        return cards

    # ------------------------------------------------------------------
    def on_close(self):
        self._apron_quit()
        self._tl_quit()
        self.power.close()
        st = self._relink
        if st is not None:
            st["cancel"] = True
        for job in list(self._jobs.values()):
            job["cancel"] = True


TAB = ShellExtras
