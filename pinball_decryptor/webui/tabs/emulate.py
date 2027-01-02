"""Emulate tab (Stern Spike 2): run a card image under the rig in
``tools/spike2_emu`` and watch that run's health.

The web port of the old Tk ``EmulatePanel``.  Same behaviour, same words;
the helpers it calls are ``webui/emulate_core.py``'s (``webui/emulate_rig.py``
re-exports them with the panel's word lists).  What the panel did to widgets
this service does to its
store namespace ``emulate``; what it did with ``after`` it does on the UI
loop; every ``wsl.exe`` / ``docker`` / rig script call stays on a worker.

Rules carried over (see ``webui/emulate_core.py``'s doc): the card is the ONLY source,
mounted read only; the user's edits ride as an override set; Stop is
verified by re-reading the status; one Start/Stop toggle owned by
``_run_label``; nothing heavy on the UI loop.

``PAD_UI_NO_RIG`` (captures, tests): no probe, no poll, no pre-cache and no
rig command runs; a user action that would run one is refused through
``_run``/``_popen`` (tests replace those two).

The launch API other tabs call (``window.service("emulate")``):
``start``, ``launch_with``, ``launch_card``, ``last_refusal``,
``set_preparing``, ``prepare_refuse``, ``prepare_cancelled``,
``launch_as_root``, ``launch_state``, ``run_ended_cb``, ``_last_up``,
``_launch_serial``; plus ``play``, ``try_it`` and ``run_card``, the
window seams (``MainWindow._modes_play`` / ``_modes_try`` / the Multi-boot
tab's Run in emulator).
"""

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from ...core import config, rigdata, runtime, sound_store, staging_work, timesync
from .. import compat, save_slots, wslg_windows
from .. import emulate_rig as rig
from ...core import boot_steps
from ...plugins.stern.boot_steps import Spike2Boot, Spike3Boot
from ..boot_show import BootShowMixin
from ..emulate_log import EmulateLogMixin
from ..emulate_menushot import MenuShotMixin
from ..emulate_modestart import EmulateModeStartMixin
from ..hd_videos_ui import HdVideosMixin
from ..gamepad_card import GamepadCardMixin
from ..see_in_game import SeeInGameMixin
from ..emulate_replay import MachineReplayMixin
from ..shellx_games import look as look_for_game
from .base import TabService, rpc
from ...core import pad_temp

log = logging.getLogger(__name__)

#: The rig is off in this session: captures and tests set it.
NO_RIG_ENV = "PAD_UI_NO_RIG"
NO_RIG_TEXT = ("the emulator rig is switched off in this session "
               "(PAD_UI_NO_RIG)")


def no_rig():
    return bool(os.environ.get(NO_RIG_ENV))


# ----------------------------------------------------------- game display
# PAD-811: where the game window goes (full screen or a window on a chosen
# monitor, borderless or framed) is tools/spike2_emu/padisplay.py's setting;
# the renderer of a running game reads it twice a second, so a change here
# moves the window at once.  padisplay is a script beside the rig, not a
# package, so it is loaded by path, once per rig folder.
_PADISPLAY = {}

#: Window mode's first rectangle: the Spike 2 screen's own size
DISPLAY_WINDOW = {"rx": 0, "ry": 0, "w": 1360, "h": 768}


def padisplay_mod():
    """The rig's padisplay module, or None when the rig has none."""
    path = os.path.join(rig.rig_dir(), "padisplay.py")
    if path in _PADISPLAY:
        return _PADISPLAY[path]
    mod = None
    if os.path.isfile(path):
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("pad_padisplay", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:                                # noqa: BLE001
            log.exception("padisplay")
            mod = None
    _PADISPLAY[path] = mod
    return mod


def physical(fn, *args):
    """``fn(*args)`` with monitors in physical pixels, for padisplay's
    monitors() and save() (which resolves against them).  The app's process
    is only system DPI aware (pywebview), which scales a monitor whose DPI
    differs from the main one's; the per-monitor context set here is this
    thread's alone and is put back after."""
    if sys.platform != "win32":
        return fn(*args)
    import ctypes
    old = None
    try:
        ctx = ctypes.windll.user32.SetThreadDpiAwarenessContext
        ctx.restype = ctypes.c_void_p
        ctx.argtypes = [ctypes.c_void_p]
        old = ctx(ctypes.c_void_p(-4))        # PER_MONITOR_AWARE_V2
    except Exception:                                    # noqa: BLE001
        ctx = None
    try:
        return fn(*args)
    finally:
        if ctx is not None and old:
            ctx(ctypes.c_void_p(old))


#: Where the Save states panel works: Windows through WSL, macOS through the
#: emulator's container, which carries criu since PAD-835, and a Linux desktop
#: whose root needs no password - the app run as root, or a sudo that asks
#: none, which the Docker image gives its user (PAD-871). Any other Linux
#: desktop has no root to run the slot scripts with: a GUI has nowhere to
#: type a password into.
def _slots_here():
    return rig.savestates_possible()


#: What the panel says on a Linux desktop without that root.
_SLOTS_NEED_ROOT = ("Save states need the emulator to run as root, and on "
                    "Linux the app can only do that without a password: "
                    "start the app as root, or let your account use sudo "
                    "without one.")


# ----------------------------------------------------------------- volume
# Item 56: the master volume / Mute control file.  emulate_core computes
# its path once, at import, from settings.json's folder; here it is computed
# at call time so a session run against a copy of settings.json (captures,
# tests) never writes beside the real one.  Same file, same shape, same
# atomic write as emulate_core.py's _load_audio_ctl/_write_audio_ctl.
def audio_ctl_file():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE),
                        "audio_ctl.json")


#: PAD-735: the playfield window's Restart game asks through this file, one
#: per rig, beside the volume file (playfield.py's RESTART_REQ names it the
#: same way). The status poll acts on it and removes it.
RESTART_REQ_S = 30


def restart_req_file(n=None):
    """``n``: the rig the window is on, when not this app's (a Spike 3 run
    on rig 1 from an app on rig 0 - PAD-1198)."""
    from ...core import rigslot
    return os.path.join(os.path.dirname(config.SETTINGS_FILE),
                        "restart_game_%d.req"
                        % (rigslot.slot() if n is None else n))


def stop_req_file(n=None):
    """PAD-1198: the playfield window's Stop emulator (and its X) asks
    through this file, one per rig, beside the restart one (playfield.py's
    stop_req_path names it the same way); the status poll acts on it."""
    from ...core import rigslot
    return os.path.join(os.path.dirname(config.SETTINGS_FILE),
                        "stop_emulator_%d.req"
                        % (rigslot.slot() if n is None else n))


def load_audio_ctl():
    try:
        with open(audio_ctl_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        gain = float(data.get("gain", 1.0))
        muted = bool(data.get("muted", False))
    except (OSError, ValueError, TypeError, AttributeError):
        return 1.0, False
    return max(0.0, min(1.0, gain)), muted


def write_audio_ctl(gain, muted):
    path = audio_ctl_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"gain": gain, "muted": muted}, f)
        os.replace(tmp, path)
    except OSError:
        pass


#: s3store.py's byte meter, through s3launch.sh (PAD-1238):
#: ``[s3store] progress <pct> <done MB> <total MB> <seconds left|->``
S3_STORE_PROGRESS = re.compile(
    r"s3launch:\s+\[s3store\] progress (\d+) (\d+) (\d+) (\d+|-)\s*$")


def _eta_text(secs):
    """'about 14 min left' / 'under a minute left'."""
    if secs < 60:
        return "under a minute left"
    mins = (secs + 30) // 60
    if mins < 90:
        return "about %d min left" % mins
    return "about %.1f h left" % (mins / 60.0)


def s3_progress_logged(line, decade):
    """Whether a Spike 3 launcher line goes to the log. The byte meter says
    where it is every 2 s, which is for the bar; the log gets one line per
    tenth of the card (*decade* is ``[last tenth logged]``, updated here)."""
    m = S3_STORE_PROGRESS.match(line)
    if not m:
        return True
    tenth = int(m.group(1)) // 10
    if tenth == decade[0]:
        return False
    decade[0] = tenth
    return True


#: The State word and the button from Cancel until the preparation has
#: really stopped (PAD-489: a Cancel that went on "Applying your
#: replacements..." read as a hang).
CANCELLING = "Canceling…"

#: The State line's ⓘ while the staging converts videos and pictures before
#: a run (PAD-489).
_CONVERT_EXPLAIN = (
    "Before the game can show your videos and pictures, each one is "
    "converted: a replacement to the card's own format, a game's own video or "
    "picture with its color profile baked in. A video is one encode, about a "
    "second for a short one on a fast PC, so a whole game's videos take "
    "minutes. A converted video is kept, so a later Start converts only what "
    "you have changed since. The time left is measured as it goes.")


def runtime_arm_lines(facts):
    """The log lines for what PAD-Runtime's setup check just put right
    (PAD-2227, PAD-2636): setupcheck.sh's ``armreg``, ``armboot`` and
    ``interopreg`` keys."""
    facts = facts or {}
    lines = []
    if facts.get("armreg") == "1":
        lines.append("[emulate] PAD-Runtime had no handler for 32-bit ARM "
                     "programs (WSL had restarted), so it registered its own.")
    if facts.get("armboot") == "1":
        lines.append("[emulate] PAD-Runtime now registers that handler itself "
                     "every time WSL starts.")
    if facts.get("interopreg") == "1":
        lines.append("[emulate] WSL had lost the ability to start Windows "
                     "programs, which sound and the playfield window need, "
                     "so PAD put it back.")
    return lines


def start_failure_text(guest, rc):
    """PAD-2227: the tab's words for a watch.sh that exited *rc* before the
    game came up.  *guest* is what followed its ``[guest]`` tags: the first
    sentences of that (the detail lines it indents stay in the log), else a
    plain "it stopped"."""
    words = " ".join(g.strip() for g in guest
                     if g.strip() and not g.startswith("  "))
    words = re.sub(r"\s+", " ", words).strip()
    if not words:
        return ("The emulator stopped before the game started (exit %d). "
                "The log has the details." % rc)
    out = ""
    for part in re.split(r"(?<=[.:])\s+", words):
        if out and len(out) + len(part) > 240:
            break
        part = part[0].upper() + part[1:]
        if part.endswith(":"):
            part = part[:-1] + "."
        out = (out + " " + part).strip()
    if not out.endswith("."):
        out += "."
    return "The emulator did not start. %s The log has the rest." % out


def _state_kind(text):
    """The chip colour for a State word (the Tk cell had one colour)."""
    if text in ("Game running",):
        return "ok"
    if text in ("Not running", "—", ""):
        return ""
    if text in ("Stuck at Tech Alerts", "Locked: US machine on 50 Hz"):
        return "warn"
    if text == "At Tech Alerts":
        return "info"
    return "acc"


#: The Stern box's screen on a Mac (padbox.sh, Spike 2 and Spike 3 alike).
#: Port 5902, never 5900: that is macOS's own Screen Sharing port, so Screen
#: Sharing refuses vnc://localhost:5900 as "your own screen" (PAD-2189).
STERN_BOX_VNC_URL = "vnc://:pinball@localhost:5902"


def _on_mac():
    """macOS: the emulator runs in a container there (PAD-2186)."""
    return sys.platform == "darwin"


class EmulateTab(BootShowMixin, EmulateLogMixin, MachineReplayMixin, EmulateModeStartMixin, SeeInGameMixin,
                 HdVideosMixin, GamepadCardMixin, MenuShotMixin, TabService):
    ns = "emulate"
    key = "Emulate"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = (
        "emulate_card_var", "emulate_savestates_var", "emulate_overrides_var",
        "emulate_country_var", "emulate_power_var", "emulate_launch_hold_var",
        "emulate_rewind_var",
    )

    BACKSTOP_MIN = rig.BACKSTOP_MIN
    POLL_MS = rig.POLL_MS
    POLL_IDLE_MS = rig.POLL_IDLE_MS
    POLL_HIDDEN_MS = 60000
    COUNTRIES = rig.COUNTRIES
    COUNTRY_GAME = rig.COUNTRY_GAME
    POWER_CHOICES = rig.POWER_CHOICES
    OVERRIDE_MODE_OBJECT = rig.OVERRIDE_MODE_OBJECT

    def __init__(self, window):
        super().__init__(window)
        # -- the window-owned variables the run logic persists ------------
        self.emulate_card_var = self.var("card", "str", "")
        self.emulate_savestates_var = self.var("savestates", "bool", True)
        self.emulate_overrides_var = self.var("overrides", "bool", False)
        # PAD-251 (DragonRR): the Scenes tab's edits have their own on/off under the opt-in
        self.emulate_scene_edits_var = self.var("scene_edits", "bool", True)
        # PAD-1197 (DragonRR): kinds of edit left out of the next runs, a comma
        # list of run_leave_out keys.  Not remembered: each session has them all.
        self.emulate_leave_out_var = self.var("leave_out", "str", "")
        # PAD-305: run with the stock colours, skipping the Color profile tab's
        # correction (the profile is made for the machine's screen, and the
        # emulator is watched on the PC's).  Not remembered: off each session.
        self.emulate_colour_stock_var = self.var("colour_stock", "bool", False)
        # PAD-389 (DragonRR): draw the game through the Machine screen, so
        # the PC shows what the machine's own screen will.  Off by default.
        self.emulate_machine_screen_var = self.var("machine_screen", "bool",
                                                   False)
        self.emulate_country_var = self.var("country", "str",
                                            rig.COUNTRY_GAME)
        self.emulate_power_var = self.var("power", "str",
                                          rig.POWER_CHOICES[0][0])
        # PAD-1487 (DragonRR): keep a served ball in the shooter lane - the
        # game's TIMED PLUNGER held at Off for the run (mechguard.py).
        # Remembered, like the rest of the machine row.
        self.emulate_launch_hold_var = self.var("launch_hold", "bool", False)
        # PAD-2547: keep the game's last minute, so F8 can go back in it
        self.emulate_rewind_var = self.var("rewind", "bool", True)
        # PAD-519: which model the board says the machine is (Premium, LE,
        # SLE ...); "" is the card's own.  Not remembered: the choices are the
        # card's, so each session starts on the card's own model.
        self.emulate_edition_var = self.var("edition", "str", "")
        # -- the panel's own ---------------------------------------------
        vol0, mute0 = load_audio_ctl()
        self._volume_var = self.var("volume", "float", round(vol0 * 100))
        self._mute_var = self.var("mute", "bool", mute0)
        self._select_var = self.var("select", "bool", False)
        self._topper_var = self.var("topper", "bool", True)
        self._assets_var = None
        self._assets_bound = False

        self._saves_token = None
        self._launch_slot = None
        # PAD-2281: (card, selector, the edits' own settings) of the run that
        # is up, so Restart game can take the edits made since
        self._run_ovr = None
        self._launch_prepare = None
        # PAD-251: the override set the running game was started with ({"assets", "out"}), so
        # a scene edited on the Scenes tab can be handed to it live (push_live_scene)
        self._live_ovr = None
        # PAD-305: the set the game runs ({"assets", "out"}) and the (card,
        # run card) it was built from, for the color switch's status line
        self._live_set = None
        self._colour_src = None
        # the Color profile tab's "Try it in the emulator": Start again once
        # the running game has stopped (a count of polls left to wait)
        self._restart_wait = 0
        # PAD-738: Restart game asked of the running session (restartgame.sh)
        self._rebooting = False
        self._launch_accepted = False
        self._launch_serial = 0
        self._loading = False
        self._proc = None
        self._copying = None
        self._copying_pct = None
        # what the ⓘ says while _copying shows: the card copy's words, or
        # the Mac container build's (PAD-769)
        self._copying_tip = rig._COPY_EXPLAIN
        self._preparing = None
        self._preparing_pct = None
        self._preparing_kind = None
        self._prep_paint_due = False
        self._cancel_prepare = False
        self.last_refusal = ""
        #: "a run this tab started has gone down" (item 127): the Modes
        #: tab's ``run_ended(serial)``; None asks the modes service at call
        #: time, as the Tk window's lambda did.
        self.run_ended_cb = None
        self._precached = None
        self._cache_open = False
        self._cache_entries = {}
        self._cache_meta = None
        self._cache_sel = []
        self._pf_proc = None
        self._clip_merger = None          # PAD-827: the run's clip sightings, folded in
        self._elog_init()                 # PAD-1071: the Sound and video log
        self._last_up = False
        self._up_seen = False           # PAD-2227: up since the last Start
        self._stop_asked = False        # PAD-2227: Stop pressed since then
        self._start_error = ""          # PAD-2227: a start that died, and why
        self._window_asked = None       # PAD-2646: the run whose window was looked for
        self._last_info = None
        self._starting = False
        self._runtime_noted = False
        self._rt_noted = False
        self._rt_pct = -10
        self._stopping = False
        self._resetting = False
        self._winresetting = False
        self._poll_job = None
        self._stopped = False
        self._vnc_opened = False
        self._started_here = False
        self._docker = None
        self._docker_busy = False
        self._docker_ticks = 0
        self._docker_cli = None
        self._docker_engine = None
        self._docker_report_next = False
        self._setup = None
        self._setup_deferred = False   # the startup probe waits for WSL (PAD-1457)
        self._rt_last = None         # the last runtime.status() the poll read
        self._setup_busy = False
        self._setup_fixing = False
        self._setup_restart_check = False
        self._setup_report_next = False
        self._setup_ticks = 0
        self._setup_said_boot = False
        self._setup_tick_job = None
        self._poll_busy = False
        self._polled_once = False
        self._select_menu = None
        self._select_why = ""
        self._select_probed = ""
        self._select_stamp = None
        self._select_touched = False
        self._which_token = 0
        self._which = None
        self._browsed = None
        #: PAD-367: is the picked card a Stern Spike 3 (LUKS-encrypted) card,
        #: which cannot be emulated? None until the pick-time probe answers;
        #: ``start()`` refuses when it is True, so a Spike 3 card never reaches
        #: the 60 GB cache copy or the fuse2fs refusal the rig would hit.
        self._spike3 = None
        self._spike3_why = ""
        self._spike3_probed = None
        self._s3_slot = None            # PAD-1090: the rig a Spike 3 run is on
        self._run_argv = None           # PAD-2664: the command of the last start, for the bot's extra games
        self._s3_restore = None         # PAD-1147: a save state to start from
        self._s3_label = None           # ...and what its state says
        self._s3_foot = None            # ...and its footer step (s3prog.py)
        #: PAD-659: the picked file is a disk tool's backup of a card (a
        #: Macrium .mrimgx), not a card image: what to say about it, "" when
        #: it is not one.  Read off the loop at pick time; ``start()``
        #: refuses with it instead of the rig's "no MBR signature".
        self._backup = ""
        self._backup_probed = None
        self._mains_note = ""       # PAD-173: what this game does about 50 Hz
        self._mains_key = None
        # PAD-519: the editions the picked card's game takes, read off its binary
        self._editions = None       # {"built", "choices"} once the probe answers
        self._editions_key = None
        self._slots_rows = None
        self._slots_total = None
        self._slots_free = None
        self._slot_by_iid = {}
        self._slot_sel = None
        self._slot_pics = {}        # {"game/slot": picture file} (PAD-2723)
        self._vals = {"state": "—", "procs": "—", "cpu": "—", "host": "—",
                      "audio": "—"}

        self.emulate_card_var.trace_add("write", self._on_card_changed)
        # PAD-173: the note belongs to the pair (card, Power), so both move it.
        self.emulate_power_var.trace_add("write", lambda *_a: self._mains_kick())
        self.emulate_overrides_var.trace_add(
            "write", lambda *_a: self._overrides_paint())
        self.emulate_overrides_var.trace_add(
            "write", lambda *_a: self._hdv_kick())
        self.emulate_scene_edits_var.trace_add(
            "write", lambda *_a: self._overrides_paint())
        self.emulate_leave_out_var.trace_add(
            "write", lambda *_a: self._overrides_paint())
        self.emulate_colour_stock_var.trace_add(
            "write", lambda *_a: self._on_colour_stock())
        self.emulate_machine_screen_var.trace_add(
            "write", lambda *_a: self._on_machine_screen())
        self._volume_var.trace_add("write", self._on_volume_change)
        self._mute_var.trace_add("write", self._on_volume_change)

        rig_ok = rig.rig_available()
        # The board as it stands when the tab opens; the status poll keeps it
        # current from then on. File reads only - see core/rigslot.py.
        try:
            from ...core import rigslot
            rigs = rigslot.board()
        except Exception:                                # noqa: BLE001
            rigs = []
        self.set(
            platform=sys.platform, no_rig=no_rig(), rig=rig_ok, rigs=rigs,
            rig_missing="" if rig_ok else self._rig_missing_text(),
            countries=[rig.COUNTRY_GAME] + list(rig.COUNTRIES),
            powers=[label for label, _env in rig.POWER_CHOICES],
            country_tip=rig.COUNTRY_TIP, power_tip=rig.POWER_TIP,
            edition_tip=rig.EDITION_TIP, editions=[], editions_on=False,
            edition_note="",
            topper_tip=rig.TOPPER_TIP, states_tip=rig.STATES_TIP,
            launch_hold_tip=rig.LAUNCH_HOLD_TIP,
            # parity: a Mac's emulator runs in an arm64 Linux, and Rewind
            # copies an x86 game's registers (padrewind.c)
            rewind_offer=sys.platform != "darwin",
            rewind_tip=rig.REWIND_TIP,
            launch_tip=rig.LAUNCH_TIP, select_tip=rig.SELECT_TIP_IDLE,
            vals=dict(self._vals), state_kind="", state_tip="", host_tip="",
            hint="",
            docker_msg="", docker_btn=None, docker_enabled=True,
            setup_msg="", setup_btn=False,
            setup_label="Set up emulator…", setup_enabled=True,
            rt_msg="", rt_btn=False, rt_label="Update emulator Linux…",
            rt_enabled=True, check_label="Check setup…", check_enabled=True,
            fixaud_enabled=rig_ok, winreset_enabled=rig_ok,
            slots=[], slots_read=False, slot_sel=None,
            slots_enabled=_slots_here(),
            slots_sum=("The slots appear with the next status poll."
                       if _slots_here() else _SLOTS_NEED_ROOT),
            game=None, which=None, mains_note="", not_card="",
            assets="", ovr_hint=rig.OVR_OFF, ovr_refused=False, left_off_notes=[],
            cache=None, rename=None, gdisp=None, gms=None, pad=None)
        self._run_label(False, False)
        # The panel wrote the control file at build so it exists before a
        # first Start (padplay.py reads it): the same here, bar captures.
        if not no_rig():
            self._on_volume_change()
        self._mr_init()     # PAD-1786: Replay a machine game (emulate_replay.py)
        self._gms_init()    # PAD-1988: Start a mode (emulate_modestart.py)
        self._hdv_init()    # PAD-2526: Sharper picture (hd_videos_ui.py)
        self._see_init()    # PAD-2289: See it in the game (webui/see_in_game.py)
        self._pad_init()    # PAD-2464: Game controller (webui/gamepad_card.py)
        # build(): the probes and the poll start once the window is up.
        self.ctx.loop.post(self._build)

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------
    def _log(self, msg):
        """Log from ANY thread (the drain and the workers call it)."""
        self.ctx.loop.post(self.window.append_log, msg)

    def _post(self, fn, *args):
        self.ctx.loop.post(fn, *args)

    def _after(self, ms, fn, *args):
        return self.ctx.loop.after(ms, fn, *args)

    def _run(self, cmd, **kw):
        """``subprocess.run`` for a rig / WSL / Docker command."""
        if no_rig():
            raise OSError(NO_RIG_TEXT)
        kw.setdefault("creationflags", rig.CREATE_FLAGS)
        return subprocess.run(cmd, **kw)

    def _popen(self, cmd, **kw):
        if no_rig():
            raise OSError(NO_RIG_TEXT)
        kw.setdefault("creationflags", rig.CREATE_FLAGS)
        return subprocess.Popen(cmd, **kw)

    def _cmd(self, script, *args, env=()):
        """``rig_cmd``; under PAD_UI_NO_RIG a plain argv that consults
        nothing (``rig_cmd`` asks core.runtime which distro to use, and off
        the main thread that question can run ``wsl.exe -l``)."""
        if no_rig():
            head = (["env"] + [str(e) for e in env]) if env else []
            return head + ["bash", "%s/%s" % (rig.rig_dir(), script)] + \
                [str(a) for a in args]
        return rig.rig_cmd(script, *args, env=env)

    def _cmd_root(self, script, *args):
        # macOS: padbox.sh runs the save-state scripts as root inside the
        # box itself (PAD-835), so the ordinary command is the root one.
        if no_rig() or sys.platform == "darwin":
            return self._cmd(script, *args)
        return rig.rig_cmd_root(script, *args)

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _card(self):
        return self.emulate_card_var.get().strip().strip('"')

    # -- an empty box takes the project's card (PAD-2673) -----------------
    def _default_card(self, assets):
        """The card an empty box stands for: the one the project was extracted from, else the one on the
        Extract tab.  "" when neither is on disk or is a card.  Stats files: a worker's job but for Start."""
        from ...core.extract_source import read_extract_source
        from ...plugins.stern.spike2_spk import is_package_name
        from ..emulate_tabs import extract_card, tab_of
        if tab_of(getattr(self.window, "current_mfr", None)) != self.ns:
            return ""
        source = str((read_extract_source(assets) or {}).get("input_path") or "")
        for path in (source, extract_card(self.window)):
            if path and os.path.isfile(path) and not is_package_name(path):
                return os.path.normpath(path)
        return ""

    def fill_card(self):
        """Put the project's card in an empty box, off the loop (this tab or Modes came forward)."""
        if self._card():
            return
        self._bind_assets()
        assets = self._assets()

        def run():
            path = self._default_card(assets)
            if path:
                self._post(apply, path)

        def apply(path):
            if not self._card() and self._assets() == assets:   # nothing picked, no other project opened, meanwhile
                self.emulate_card_var.set(path)
        self._thread(run)

    def _fill_card_now(self):
        """The same at Start, which reads the card at once."""
        if self._card():
            return
        self._bind_assets()
        path = self._default_card(self._assets())
        if not path:
            return
        self.emulate_card_var.set(path)
        from ...plugins.stern.spike3 import is_spike3_card
        if is_spike3_card(path):    # parity: dispatch, a Spike 3 card starts on its own rig
            # the pick-time probe has not answered yet
            self._spike3_probed, self._spike3, self._spike3_why = self._card(), True, ""

    def _set(self, key, text):
        self._vals[key] = text
        extra = {}
        if key == "state":
            extra["state_kind"] = _state_kind(text)
        self.set(vals=dict(self._vals), **extra)

    def _hint(self, text):
        self.set(hint=text or "")

    def _footer(self, kind, pct=None, text=""):
        """Item 78: ``MainWindow.set_emulate_progress``, tagged with this
        tab so a hidden panel's poll never paints the footer."""
        try:
            self.window.set_emulate_progress(kind, pct, text, tab=self.key)
        except Exception:                                # noqa: BLE001
            log.exception("set_emulate_progress")

    def _rig_missing_text(self):
        d = rig.rig_dir()
        if sys.platform == "darwin":
            return ("The emulator rig was not found in %s.\n\n"
                    "It ships with the app. On macOS it runs in a "
                    "container — the emulator needs Linux — and shows "
                    "its picture over VNC, which Screen Sharing opens "
                    "with nothing to install.\n\n"
                    "Docker Desktop is required. Set PAD_EMU_DIR if the "
                    "rig is somewhere else." % d)
        if sys.platform != "win32":
            return ("The emulator rig was not found in %s.\n\n"
                    "It ships with the app, in tools/spike2_emu. Re-run "
                    "the installer, or set PAD_EMU_DIR to point at that "
                    "folder.\n\n"
                    "There is no setup step once it is found: the "
                    "first run builds the guest filesystem out of the "
                    "card you pick, and compiles the shim and the "
                    "renderer." % d)
        return ("The emulator rig was not found in %s.\n\n"
                "It ships with the app, so this usually means an "
                "upgrade over a copy that predates it, or a checkout "
                "without tools/spike2_emu. Re-run the installer, or "
                "set PAD_EMU_DIR to point at that folder.\n\n"
                "There is no setup step once it is found: the "
                "first run builds the guest filesystem out of the "
                "card you pick, and compiles the shim and the "
                "renderer." % d)

    # ------------------------------------------------------------------
    # build / hooks
    # ------------------------------------------------------------------
    def _build(self):
        # Save states are simply on (item 13): the panel held this true at
        # build so an anchor saved under the old default cannot turn it off.
        self.emulate_savestates_var.set(True)
        self._bind_assets()
        self._select_probe_kick()
        self._spike3_kick()
        self._backup_kick()
        self._gms_kick()
        self._hdv_kick()
        self._display_paint()
        if no_rig() or self._stopped:
            return
        if sys.platform == "darwin":
            self._docker_check()
        else:
            # not at app start while WSL is down: the probe would boot it
            # (PAD-1457); the poll that first sees the rig up runs it, or
            # this tab's first showing does
            self._setup_check(unless_asleep=True)
        self._schedule_poll()

    def _bind_assets(self):
        """The Write tab's Assets Folder, SHARED not copied (PAD-103)."""
        if self._assets_bound:
            return
        var = getattr(self.window, "write_assets_var", None)
        if var is None:
            return
        self._assets_var = var
        self._assets_bound = True
        try:
            var.trace_add("write", lambda *_a: (self._overrides_paint(),
                                                self._which_kick()))
        except Exception:                                # noqa: BLE001
            pass
        self._overrides_paint()
        self._which_kick()

    def on_manufacturer(self, mfr):
        self._bind_assets()
        self._overrides_paint()
        self._pad_sync()
        self.menu_run_end()

    def rail_needs(self):
        # PAD-1090: a Spike 3 card is unusable without the user's OTP key
        return "spike3key" if self._spike3_era() else None

    def on_show(self):
        self._bind_assets()
        if getattr(self, "_setup_deferred", False):
            # the user came to the emulator: the setup notice is worth the
            # boot now (PAD-1457 put it off at app start)
            self._setup_check()
        self.fill_card()
        if self._spike3_probed is None:
            self._spike3_kick()
        # the Stern ladder, then what the last poll said (Tk showed idle
        # here and let the next poll repaint; this is that repaint, early)
        try:
            self._show_phases()
        except Exception:                                # noqa: BLE001
            pass
        self._paint_footer()
        # a monitor plugged in or out since: the picker lists them as now
        self._display_paint()
        self._hdv_on_show()
        self._pad_sync()

    def on_hide(self):
        self._pad_sync()

    def _pad_cmd(self):
        """The controller helper: on the slot a Spike 3 run is on, else this app's own rig."""
        if self._s3_slot is not None:   # parity: dispatch, each era has its own rig
            return rig.spike3_pad_cmd(self._s3_slot)
        return super()._pad_cmd()

    def on_close(self):
        self._stopped = True
        self._pad_stop()
        if self._poll_job is not None:
            self.ctx.loop.after_cancel(self._poll_job)
            self._poll_job = None

    def emulate_shutdown(self):
        """App quit: the window's fan-out (``emulate_shutdown``)."""
        self.shutdown_sync()

    def machine_choices(self, key):
        """The allowed values of the global machine settings, for the app's
        ``_restore_emulate_machine``."""
        if key == "emulate_country":
            return [rig.COUNTRY_GAME] + list(rig.COUNTRIES)
        if key == "emulate_power":
            return [label for label, _env in rig.POWER_CHOICES]
        return []

    # ------------------------------------------------------------------
    # the card path and what follows it
    # ------------------------------------------------------------------
    def _on_card_changed(self, *_a):
        look_for_game(self.window, self.emulate_card_var.get())
        self.set(game=self._card_game())
        self._slots_paint()
        self._backup_kick()
        self._spike3_kick()
        self._precache_kick()
        self._select_probe_kick()
        self._which_kick()
        self._mains_kick()
        self._editions_kick()
        self._gms_kick()
        self._hdv_kick()

    # -- which card this is, next to the project (PAD-199) ----------------
    def _which_kick(self):
        """Work out, off the loop, whether the card picked to run is the
        project's own (the one it was extracted from, or one PAD built from
        it).  The header and the Apply box follow the project, the run
        follows this field, and the page never said when those differ."""
        self._which_token += 1
        token = self._which_token
        card, assets = self._card(), self._assets()
        if not card or not assets:
            self._which = None
            self.set(which=None)
            return

        def run():
            from ...core.extract_source import card_relation
            try:
                rel = card_relation(card, assets, measure=True)
            except Exception:                            # noqa: BLE001
                rel = None
            self._post(self._which_apply, token, rel)

        self._thread(run)

    def _which_apply(self, token, rel):
        if token != self._which_token:
            return
        self._which = rel
        card = self._card()
        if (rel is not None and card and card == self._browsed
                and rel.get("kind") in ("other", "other_build")
                and self.emulate_overrides_var.get()):
            # A card picked with Browse that is not the project's runs as
            # it is: left ticked, the box laid the project's edits over it
            # and the run looked like the project's card, not the one
            # picked (PAD-205).  Ticking it again is one click.
            self.emulate_overrides_var.set(False)
            self._log("[emulate] %s is not your project's card, so it runs "
                      "as it is: \"Apply my replaced assets on top\" was "
                      "unticked. Tick it to run your edits on top of it."
                      % os.path.basename(card))
        self._browsed = None
        if rel is not None:
            same = os.path.normcase(os.path.abspath(self._card()))
            for key in ("source", "build"):
                if rel.get(key) and os.path.normcase(
                        os.path.abspath(rel[key])) == same:
                    rel = dict(rel, **{key: ""})
        self.set(which=rel)

    # -- is the picked card a Spike 3 (encrypted) card? (PAD-367) ---------
    def _spike3_kick(self):
        """Ask the rig, off the loop, whether the picked card is a Stern Spike 3
        card - which cannot be emulated, its partitions being LUKS-encrypted
        with a key kept in the machine.  Answered the moment a card is picked,
        so the user is told up front and ``start()`` can refuse without the
        rig's 60 GB cache copy and fuse2fs refusal.
        """
        path = self._card()
        if path == self._spike3_probed:
            return
        self._spike3_probed = path
        self._spike3 = None
        self._spike3_why = ""
        if not (path and not no_rig() and rig.rig_available()
                and os.path.isfile(os.path.join(rig.rig_dir(), "parts.py"))):
            return

        # off screen (the card the app opened with), the question waits
        # for WSL to be up rather than booting it (PAD-1457); a card picked
        # on this tab is answered at once
        visible = self._tab_visible()

        def run():
            if not visible and self._rig_asleep():
                self._spike3_probed = None
                return
            if _on_mac():
                # PAD-2186: the container cannot be asked, so the app reads
                # the card itself - the box would otherwise try to build its
                # guest from it and fail in debugfs
                is3, why = rig.spike3_here(path)
                if is3 is not None:
                    self._post(self._spike3_apply, path, is3, why)
                return
            try:
                cmd = rig.spike3_cmd(path)
            except Exception:                            # noqa: BLE001
                cmd = None
            if cmd is None:
                return
            try:
                r = self._run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              timeout=rig._MULTIBOOT_PROBE_S)
                out = (r.stdout or b"").decode("utf-8", "replace")
            except Exception:                            # noqa: BLE001
                return
            is3, why = rig.parse_spike3(out)
            self._post(self._spike3_apply, path, is3, why)

        self._thread(run)

    # -- is the picked file a backup of a card, not one? (PAD-659) -------
    def _backup_kick(self):
        """Read, off the loop, whether the picked file is a disk tool's
        backup of a card (Macrium, Acronis, a zip...) rather than the card's
        bytes.  Said on the card panel the moment it is picked: the rig only
        found out at Start, as "no MBR signature" deep in its log."""
        path = self._card()
        if path == self._backup_probed:
            return
        self._backup_probed = path
        self._backup = ""
        self.set(not_card="")
        if not path:
            return

        def run():
            # not_a_card: a backup, or a file off the card's boot partition
            # (D:\stern-spike2.dtb, PAD-659) - no card image at all
            from ...core.backup_image import not_a_card
            try:
                why = not_a_card(path)
            except Exception:                            # noqa: BLE001
                why = ""
            if why:
                self._post(self._backup_apply, path, why)

        self._thread(run)

    def _backup_apply(self, path, why):
        if path != self._backup_probed:
            return
        self._backup = why
        # the chip read a "title" off the backup's file name: there is none
        self.set(not_card=why, game=None)
        self._log("[emulate] " + why)

    def _spike3_apply(self, path, is3, why):
        if path != self._spike3_probed:
            return
        was = self._spike3
        self._spike3 = is3
        self._spike3_why = why or ""
        if bool(was) != bool(is3):
            # the save states listed are the Spike 3 rig's or Spike 2's
            self.slots_refresh()
            # the sharper picture has other sizes for a Spike 3 card
            self._hdv_kick()
        if is3 and rig.spike3_rig_present():
            self._log("[emulate] %s is a Stern Spike 3 card: Start runs it on "
                      "the Spike 3 emulator. The first run of a card decrypts "
                      "it with YOUR card's OTP key (Extract tab, Spike 3 "
                      "unlock) and takes a few minutes."
                      % os.path.basename(path))
        elif is3:
            self._log("[emulate] %s is a Stern Spike 3 card and cannot be "
                      "emulated: its partitions are encrypted with a key kept "
                      "in the machine, not on the card%s."
                      % (os.path.basename(path),
                         " (%s)" % why if why else ""))

    @rpc
    def use_card(self, key):
        """Switch the card to run to the project's extracted card
        (``"source"``) or its newest build (``"build"``)."""
        path = (self._which or {}).get(key) or ""
        if key not in ("source", "build") or not path:
            return False
        self.emulate_card_var.set(os.path.normpath(path))
        return True

    def _card_game(self):
        path = self._card()
        if not path:
            return None
        base = path.replace("\\", "/").rsplit("/", 1)[-1]
        m = re.match(r"([a-z0-9_]+?)-\d", base.lower())
        return m.group(1) if m else None

    @rpc
    def browse(self):
        # The folder of the current card by STRING only: a stat of a card on
        # a sleeping NAS share would freeze the loop before the picker even
        # opened (Tk's Browse did no filesystem call at all).  The picker
        # itself runs off the loop and copes with a folder that is gone.
        card = self._card()
        path = self.window.ask_open(
            "emulate_card", "Pick a Spike 2 card image",
            [("Card images", "*.raw *.img"), ("All files", "*.*")],
            initialdir=os.path.dirname(card) if card else None)
        if path:
            path = os.path.normpath(path)
            if path != card:
                self._browsed = path
            self.emulate_card_var.set(path)
        return path or ""

    def _precache_kick(self):
        if sys.platform == "darwin" or no_rig() or not rig.rig_available():
            return
        path = self._card()
        if not path or path == self._precached:
            return
        if self._proc is not None or self._last_up or self._starting:
            return

        def run():
            if not os.path.isfile(path) or path == self._precached:
                return
            self._precached = path
            # a Spike 3 card runs on its own rig, from its own store: copying
            # its 60 GB into the Spike 2 card cache helps nothing (PAD-1090)
            try:
                from ...plugins.stern import spike3 as _s3
                if _s3.is_spike3_card(path):  # parity: Spike 3 cards are not cached like Spike 2 ones
                    return
            except Exception:                            # noqa: BLE001
                pass
            try:
                cmd = self._cmd("cardmount.sh", rig.wsl_path(path),
                                "--precache")
                self._popen(cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
                self._log("[emulate] pre-caching %s in the background"
                          % os.path.basename(path))
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] pre-cache failed to start: %s" % exc)

        self._thread(run)

    # -- boot selector (item 90): the CARD decides, a hand overrides -----
    @rpc
    def set_select(self, value):
        self._select_var.set(bool(value))
        self._select_touched = True
        self._select_hint()
        return True

    def _select_hint(self, busy=False):
        tip = rig.SELECT_TIP_IDLE
        if busy:
            tip = rig.SELECT_TIP_BUSY
        elif self._select_menu is True:
            tip = ("This card carries a boot menu"
                   + (" (%s)" % self._select_why if self._select_why else "")
                   + ".\n\nThe emulator shows it before the game, exactly as "
                     "the machine does. Untick to skip it and boot the first "
                     "image straight away.")
        elif self._select_menu is False:
            tip = ("This card has no boot menu"
                   + (" - %s" % self._select_why if self._select_why else "")
                   + ".\n\nThere is nothing to choose between, so the game "
                     "boots straight away. Tick it anyway to force a menu.")
        elif self._select_why:
            tip = ("Nobody could tell whether this card carries a boot menu "
                   "- %s.\n\nThe emulator asks the card again when it starts, "
                   "so leave this alone unless you want to force the answer: "
                   "tick it for a menu, untick it for none."
                   % self._select_why)
        self.set(select_tip=tip, select_menu=self._select_menu)

    def _select_probe_kick(self):
        path = self._card()
        if path != self._select_probed:
            self._select_probed = path
            self._select_stamp = None
            self._select_menu = None
            self._select_why = ""
            self._select_touched = False
            self._select_var.set(False)
            self._select_hint()
        if no_rig():
            return
        if not (path and sys.platform != "darwin" and rig.rig_available()
                and os.path.isfile(os.path.join(rig.rig_dir(), "parts.py"))):
            return
        self._select_hint(busy=True)
        stamp_now = self._select_stamp

        def run():
            try:
                cmd = rig.multiboot_cmd(path)   # built off the UI loop
            except Exception:                            # noqa: BLE001
                cmd = None
            if cmd is None:
                self._post(self._select_apply, path, None, None, None)
                return
            try:
                st = os.stat(path)
            except OSError as exc:
                self._post(self._select_apply, path, "unknown",
                           "cannot read %s: %s"
                           % (os.path.basename(path) or path,
                              getattr(exc, "strerror", exc)), None)
                return
            stamp = (st.st_mtime, st.st_size)
            if stamp == stamp_now:
                self._post(self._select_apply, path, None, None, stamp)
                return
            try:
                r = self._run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              timeout=rig._MULTIBOOT_PROBE_S)
                out = (r.stdout or b"").decode("utf-8", "replace")
            except Exception:                            # noqa: BLE001
                self._post(self._select_apply, path, "unknown",
                           "the card could not be asked here", None)
                return
            state, why = rig.parse_multiboot(out)
            self._post(self._select_apply, path, state, why, stamp)

        self._thread(run)

    def _select_apply(self, path, state, why, stamp=None):
        if path != self._select_probed:
            return
        if stamp is not None:
            self._select_stamp = stamp
        if state is not None:
            self._select_menu = {"yes": True, "no": False}.get(state)
            self._select_why = why or ""
            if not self._select_touched and self._select_menu is not None:
                self._select_var.set(self._select_menu)
        self._select_hint()

    # -- does this game HAVE a mains lock? (PAD-173) -----------------------
    #
    # The Power row's "50 Hz mains, US machine" is the setup a US game refuses
    # to run on, and the emulator sets it up faithfully - but whether the
    # refusal comes is the GAME'S decision, and the builds do not agree (see
    # plugins/stern/mains_check.py, where both shapes are decoded).  Sam
    # picked it twice, saw his game start both times, and reported it as a
    # bug; it was his game's own code.  So the card is asked, and the answer
    # sits beside the row rather than the app promising a lock.
    def _mains_kick(self):
        """Probe the picked card, off the loop, when the lock is selected."""
        card = self._card()
        want = (self.emulate_power_var.get() == rig.POWER_CHOICES[2][0]
                and bool(card))
        if not want:
            self._mains_note = ""
            self.set(mains_note="")
            return
        from ...plugins.stern import mains_check
        stamp = mains_check.cache_stamp(card)
        key = (card, stamp)
        if key == self._mains_key:
            return
        self._mains_key = key

        def run():
            title, verdict = mains_check.verdict_card(card)
            self._post(self._mains_apply, key,
                       mains_check.sentence(title, verdict))

        self._thread(run)

    def _mains_apply(self, key, note):
        if key != self._mains_key:      # the card or the row moved on
            return
        self._mains_note = note
        self.set(mains_note=note)

    # -- the edition (PAD-519) ---------------------------------------------
    #
    # A Premium/LE card runs every Premium, LE and SLE of its title; the board
    # says which one the machine is (plugins/stern/cabinet_model.py).  The
    # choices are the card's own game program's answer, read when the card is
    # picked, so a Pro card (which is Pro whatever the board says) gets none.
    def _editions_kick(self):
        card = self._card()
        from ...plugins.stern import mains_check
        key = (card, mains_check.cache_stamp(card)) if card else None
        if key == self._editions_key:
            return
        self._editions_key = key
        self._editions = None
        self._editions_paint()
        if not card or key[1] is None:
            return

        def run():
            from ...plugins.stern import cabinet_model
            _title, ed = cabinet_model.editions_card(card)
            self._post(self._editions_apply, key, ed)

        self._thread(run)

    def _editions_apply(self, key, ed):
        if key != self._editions_key:   # the card moved on
            return
        self._editions = ed
        self._editions_paint()

    def _editions_paint(self):
        ed = self._editions or {}
        built, choices = ed.get("built") or "", ed.get("choices") or []
        own = rig.edition_own_label(built)
        options = [{"value": "", "label": own}] + [
            {"value": name, "label": name} for name, _code in choices
            if name != built]
        if self.emulate_edition_var.get() not in [o["value"] for o in options]:
            self.emulate_edition_var.set("")
        self.set(editions=options, editions_on=bool(choices),
                 edition_note=rig.edition_note(self._editions, built))

    def _edition_env(self):
        """PAD_MODEL for the run: the picked edition's code, or the engine's
        "999" (the card's own) - always sent, so a board an earlier run made an
        SLE goes back to the card's own. Also before the card's choices are
        read (PAD-2281): a Start pressed that early and the next one must not
        look like two ways to start the game, which costs a boot."""
        choices = dict((self._editions or {}).get("choices") or [])
        from ...plugins.stern import cabinet_model
        code = choices.get(self.emulate_edition_var.get(), cabinet_model.WILDCARD)
        return ["PAD_MODEL=%s" % code]

    # -- the machine row (PAD-149) -----------------------------------------
    def _machine_env(self):
        env = []
        try:
            index = rig.COUNTRIES.index(self.emulate_country_var.get())
        except ValueError:
            index = None
        if index is not None:
            env += ["PAD_CAB_DIP=%d" % index, "PAD_COUNTRY=%d" % index]
        power = self.emulate_power_var.get()
        for label, extra in rig.POWER_CHOICES:
            if label == power:
                env.extend(extra)
                break
        return env

    # -- the overrides opt-in (PAD-103) ------------------------------------
    def _assets(self):
        var = self._assets_var
        try:
            return var.get().strip() if var is not None else ""
        except Exception:                                # noqa: BLE001
            return ""

    def _overrides_paint(self):
        assets = self._assets()
        if not self.emulate_overrides_var.get():
            text = rig.OVR_OFF
        elif not assets:
            text = rig.OVR_NO_ASSETS
        else:
            text = rig.OVR_ON
        if assets and os.path.isdir(assets):
            text += " " + self._ovr_carries(assets)
        # The whole paragraph, as Tk showed it: the ON text names the cost
        # (Start re-encodes first) and that a Replace-tab pick is written
        # into the project folder at Start, and neither may hide behind a
        # hover (must survive #4).
        self.set(assets=assets, ovr_hint=text, ovr_refused=False,
                 scene_edits_offer=bool(assets) and self._project_has_scene_edits(assets),
                 leave_out_offer=self._leave_out_offer(assets),
                 left_off_notes=self._left_off_notes(assets))
        self._refresh_colour_note()

    def _left_off_notes(self, assets):
        """PAD-2206: with the project's edits run on top, the files a run leaves out because their Service menu
        row is not ticked (music modes, audio profiles), said before Start rather than only in the run's log."""
        if not assets or not self.emulate_overrides_var.get() or not os.path.isdir(assets):
            return []
        from ...plugins.stern import sound_modes
        try:
            return sound_modes.left_off_notes(assets)
        except Exception:                                # noqa: BLE001 - the note just isn't shown
            return []

    def _refresh_colour_note(self):
        """PAD-305: offer "stock colours" only while the project has a color
        profile staged (the Color profile tab)."""
        from ...core import colour_profile
        assets = self._assets()
        try:
            on = bool(assets) and colour_profile.for_project(assets) is not None
        except Exception:                                # noqa: BLE001
            on = False
        self.set(colour_offer=on)

    def _leave_out(self):
        """PAD-1197: the kinds this run leaves out (run_leave_out keys)."""
        from ...plugins.stern import run_leave_out
        try:
            return run_leave_out.clean(self.emulate_leave_out_var.get())
        except Exception:                                # noqa: BLE001
            return ()

    def _leave_out_offer(self, assets):
        """PAD-1197: ``[{key, label, tip, on}]``, a tick for each kind the
        project can leave out of a run.  A kind left out stays offered while
        it is, so it can always be put back."""
        from ...plugins.stern import run_leave_out
        try:
            keys = set(run_leave_out.offered(assets)) | set(self._leave_out())
        except Exception:                                # noqa: BLE001
            return []
        left = set(self._leave_out())
        return [{"key": k, "label": label, "tip": tip, "on": k in left}
                for k, label, tip in run_leave_out.KINDS if k in keys]

    @rpc
    def set_leave_out(self, key, on):
        """PAD-1197: a "Leave out of this run" tick was flipped."""
        from ...plugins.stern import run_leave_out
        left = set(self._leave_out())
        if on:
            left.add(str(key))
        else:
            left.discard(str(key))
        self.emulate_leave_out_var.set(",".join(run_leave_out.clean(left)))

    def _project_has_scene_edits(self, assets):
        try:
            from ...plugins.stern import scene_edit, scene_variants, text_colour
            # PAD-438: a line of text with the colour profile on is a scene edit too
            return bool(scene_edit.load(assets)) or any(
                scene_variants.scene_edits(assets, n)             # PAD-2256: a theme's own
                for n in range(2, len(scene_variants.set_names(assets)) + 1)) or os.path.isfile(
                os.path.join(assets, *scene_edit.RELDIR, scene_edit.BUILT_FILENAME)) or bool(
                text_colour.cards_with_lines(assets))
        except Exception:                                # noqa: BLE001
            return False

    def _ovr_carries(self, assets):
        """PAD-251: say that scene edits (and modes, when the mode maker is on) ride along."""
        n = scenes = 0
        try:
            from ...plugins.stern import scene_edit
            edits = scene_edit.load(assets)
            n, scenes = sum(len(v) for v in edits.values()), len(edits)
        except Exception:                                # noqa: BLE001
            pass
        modes_on = False
        fn = getattr(self.window, "modes_preview_on", None)
        if callable(fn):
            try:
                modes_on = bool(fn())
            except Exception:                            # noqa: BLE001
                modes_on = False
        # PAD-2115: a Spike 3 set always carries the Scenes tab's edits (no tick for them there)
        return rig.ovr_carries(n, scenes, modes_on,
                               scenes_on=self._scene_edits_on() or self._spike3_era())

    def _overrides_wanted(self):
        if self._stock_run or not self.emulate_overrides_var.get() or self._assets_var is None:
            return None
        assets = self._assets()
        if not assets:
            return None
        return (self._card(), assets)

    # ------------------------------------------------------------------
    # volume (item 56): LIVE, never greyed
    # ------------------------------------------------------------------
    def _on_volume_change(self, *_a):
        if getattr(self, "_following_audio", False):
            return
        try:
            gain = max(0.0, min(1.0, float(self._volume_var.get()) / 100.0))
        except (TypeError, ValueError):
            gain = 1.0
        write_audio_ctl(gain, bool(self._mute_var.get()))

    def _follow_audio_ctl(self):
        """PAD-204: the virtual playfield window writes the same file from its
        status bar, so the slider follows it on the status poll. It never
        writes the file back: setting the two vars one at a time would
        otherwise save the new volume beside the OLD mute in between."""
        gain, muted = load_audio_ctl()
        vol = round(gain * 100)
        self._following_audio = True
        try:
            try:
                if round(float(self._volume_var.get())) != vol:
                    self._volume_var.set(vol)
            except (TypeError, ValueError):
                pass
            if bool(self._mute_var.get()) != muted:
                self._mute_var.set(muted)
        finally:
            self._following_audio = False

    # ------------------------------------------------------------------
    # Docker (macOS)
    # ------------------------------------------------------------------
    def _docker_check(self):
        if self._docker_busy or sys.platform != "darwin" or no_rig():
            return
        self._docker_busy = True

        def run():
            state = None
            try:
                state = self._docker_probe()
            finally:
                self._docker_busy = False
                self._post(self._docker_back, state)

        self._thread(run)

    def _docker_probe(self):
        self._docker_cli = rig.docker_cli()
        self._docker_engine = rig.docker_engine()
        return rig.docker_state()

    def _docker_back(self, state):
        if self._stopped:
            return
        if state is not None:
            self._docker_apply(state)
        else:
            self._docker_report_if_asked(None)

    def _docker_report_if_asked(self, state):
        if not self._docker_report_next:
            return
        self._docker_report_next = False
        for line in rig.setup_report_darwin(state, self._docker_cli,
                                            self._docker_engine):
            self.log("[emulate] " + line)
        self.set(check_label="Check setup…", check_enabled=True)

    def _docker_apply(self, state):
        self._docker = state
        self._docker_report_if_asked(state)
        if state == "ok":
            self.set(docker_btn=None, setup_btn=False, docker_msg="")
            # the first read of the slots: with no run up the status poll
            # has no saves stamp to report, so it never asks (PAD-835)
            if self._slots_rows is None:
                self.slots_refresh()
            return
        plan = (rig.engine_setup_plan(self._docker_cli)
                if state in ("engineless", "absent") else None)
        if state == "stopped":
            eng = self._docker_engine
            label = eng[0] if eng else "Docker Desktop"
            msg = ("Docker is installed but not running, and the "
                   "emulator runs inside it. Click “Start Docker”, or "
                   "start %s yourself and give it a moment to come up."
                   % label)
        elif state == "engineless":
            msg = ("The docker command is installed here (%s), but "
                   "nothing on this Mac can run a container: on macOS "
                   "docker is only the client, and the containers "
                   "themselves need a Linux machine behind it."
                   % (self._docker_cli or "found on PATH")
                   + (rig.plan_sentence(plan) if plan else
                      " Docker Desktop, OrbStack and Colima each "
                      "provide one; the button below opens the Docker "
                      "Desktop download page."))
        else:
            msg = ("Docker is required to emulate on macOS: the game is "
                   "a Linux program and a container is how this Mac "
                   "runs one. It is a one-time install."
                   + (rig.plan_sentence(plan) if plan else
                      "\nThe button below opens the download page."))
        if plan:
            self.set(docker_msg=msg, docker_btn=None, setup_btn=True)
        else:
            self.set(docker_msg=msg, setup_btn=False,
                     docker_btn=("Start Docker" if state == "stopped"
                                 else "Get Docker…"))

    @rpc
    def docker_fix(self):
        if self._setup_fixing:
            return False
        if self._docker == "stopped":
            self._docker_start_engine()
            return True
        self._docker_download()
        return True

    def _docker_download(self):
        self.window.open_link(rig.DOCKER_URL)
        self.log("[emulate] opened %s - install it, then click Start "
                 "emulator again" % rig.DOCKER_URL)

    def _docker_start_engine(self):
        eng = self._docker_engine
        if eng and eng[1] == "cli":
            self.log("[emulate] starting %s; the first start takes a couple "
                     "of minutes" % eng[0])
            start_cmd = ([eng[2], "machine", "start"] if eng[0] == "Podman"
                         else [eng[2], "start"])
            self._run_engine_setup([("starting %s" % eng[0],
                                     start_cmd, False)])
            return
        target = eng[2] if eng else "Docker"
        label = eng[0] if eng else "Docker Desktop"
        try:
            self._popen(["open", "-a", target])
            self.log("[emulate] starting %s; it takes a moment to come up"
                     % label)
        except Exception as exc:                         # noqa: BLE001
            self.log("[emulate] could not start %s: %s" % (label, exc))
        self._after(4000, self._docker_check)

    def _run_engine_setup(self, phases):
        self._setup_fixing = True
        self.set(setup_enabled=False, setup_label="Setting up…",
                 docker_enabled=False)

        def run():
            ok = True
            try:
                for label, argv, admin in phases:
                    argv = argv() if callable(argv) else argv
                    if not argv:
                        ok = False
                        self._log("[emulate] %s: the command it needs is not "
                                  "on this Mac, even after the install above."
                                  % label)
                        break
                    ok = self._run_step(label, argv, admin)
                    if not ok:
                        break
            except Exception as exc:                     # noqa: BLE001
                ok = False
                self._log("[emulate] setup failed: %s" % exc)
            if ok:
                self._log("[emulate] the container engine is installed and "
                          "running; this Mac can emulate now.")
            self._setup_fixing = False
            self._post(self._setup_recheck)

        self._thread(run)

    def _run_step(self, label, argv, admin):
        self._log("[emulate] %s: %s" % (label, " ".join(argv)))
        if not admin:
            try:
                proc = self._popen(argv, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] could not start %s: %s" % (argv[0], exc))
                return False
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._log("[emulate] " + line)
            rc = proc.wait()
            if rc:
                self._log("[emulate] %s did not finish (exit %s)."
                          % (label, rc))
            return rc == 0
        work = pad_temp.mkdtemp(prefix="pad_engine_")
        script = os.path.join(work, "setup.sh")
        out = os.path.join(work, "setup.log")
        with open(script, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n" + " ".join(shlex.quote(a) for a in argv)
                    + "\n")
        shell = "/bin/sh %s > %s 2>&1" % (shlex.quote(script),
                                          shlex.quote(out))
        osa = ('do shell script "%s" with administrator privileges'
               % shell.replace("\\", "\\\\").replace('"', '\\"'))
        try:
            proc = self._popen(["osascript", "-e", osa],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] could not ask macOS for permission: %s" % exc)
            return False
        seen = 0
        while proc.poll() is None:
            seen = self._tail(out, seen)
            time.sleep(0.5)
        self._tail(out, seen)
        err = (proc.stderr.read() or b"").decode("utf-8", "replace")
        shutil.rmtree(work, ignore_errors=True)
        if proc.returncode == 0:
            return True
        if "-128" in err or "cancel" in err.lower():
            self._log("[emulate] setup canceled; nothing was changed.")
        else:
            self._log("[emulate] %s did not finish. %s"
                      % (label, err.strip() or "See the lines above."))
        return False

    def _tail(self, path, seen):
        try:
            with open(path, "rb") as f:
                f.seek(seen)
                data = f.read()
        except OSError:
            return seen
        if not data:
            return seen
        text = data.decode("utf-8", "replace")
        keep = text.rsplit("\n", 1)
        done = keep[0] if len(keep) > 1 else ""
        for line in done.splitlines():
            if line.strip():
                self._log("[emulate] " + line.rstrip())
        return seen + len(done.encode("utf-8")) + (1 if len(keep) > 1 else 0)

    # ------------------------------------------------------------------
    # setup probe (Windows / Linux)
    # ------------------------------------------------------------------
    def _setup_check(self, unless_asleep=False):
        if self._setup_busy or sys.platform == "darwin" or no_rig():
            return
        self._setup_busy = True
        self._setup_ticks = 0
        self._setup_deferred = False

        def run():
            facts = None
            try:
                if unless_asleep and self._rig_asleep():
                    self._setup_deferred = True
                    return
                facts = rig.setup_state()
                for line in runtime_arm_lines(facts):
                    self._post(lambda line=line: self.log(line))
                if sys.platform == "win32":
                    # warm the launch's account answer here, off the UI
                    # loop: launch_as_root() is asked from the loop (the
                    # Modes tab's Try it) and wsl_home() caches it
                    rig.wsl_home()
            except Exception:                            # noqa: BLE001
                log.exception("emulate setup probe")
            finally:
                self._post(self._setup_back, facts)

        self._thread(run)
        self._setup_tick_job = self._after(250, self._setup_tick)

    def _setup_tick(self):
        """The Tk drain's ticking half: a probe out this long is the first
        wsl.exe after a reboot booting the VM, and the tab says so."""
        self._setup_tick_job = None
        if self._stopped or not self._setup_busy:
            return
        self._setup_ticks += 1
        if self._setup_ticks == rig._WSL_BOOT_TICKS and \
                sys.platform == "win32":
            self._setup_said_boot = True
            self._set("state", "Starting WSL…")
            self._hint(rig._WSL_BOOT_TEXT)
            self.log("[emulate] starting WSL — the first start after a "
                     "Windows reboot can take a minute")
        self._setup_tick_job = self._after(250, self._setup_tick)

    def _setup_back(self, facts):
        self._setup_busy = False
        if self._setup_tick_job is not None:
            self.ctx.loop.after_cancel(self._setup_tick_job)
            self._setup_tick_job = None
        if self._stopped:
            return
        if self._setup_said_boot:
            self._setup_said_boot = False
            self._set("state", "—")
            self._hint("")
        if facts is not None:
            self._setup_apply(facts)
        else:
            self._setup_report_if_asked(None)

    @rpc
    def check_setup(self):
        """“Check setup…”: re-probe and ALWAYS report in full to the log."""
        if self._setup_busy:
            return False
        self.set(check_label="Checking…", check_enabled=False)
        self.log("[emulate] checking what this PC needs…")
        if no_rig():
            self.log("[emulate] " + NO_RIG_TEXT)
            self.set(check_label="Check setup…", check_enabled=True)
            return False
        if sys.platform == "darwin":
            self._docker_report_next = True
            self._docker_check()
            if not self._docker_busy:
                self._docker_report_if_asked(self._docker)
            return True
        self._setup_report_next = True
        self._setup_check()
        return True

    def _setup_report_if_asked(self, facts):
        if not self._setup_report_next:
            return
        self._setup_report_next = False
        for line in rig.setup_report(facts):
            self.log("[emulate] " + line)
        self.set(check_label="Check setup…", check_enabled=True)

    def _setup_apply(self, facts):
        self._setup = facts
        self._setup_report_if_asked(facts)
        if self._setup_restart_check:
            self._setup_restart_check = False
            if facts and not rig.setup_ok(facts):
                self.log("[emulate] the restart took the 32-bit ARM handler "
                         "with it, so the emulator cannot start until it is "
                         "registered again — press “Set up emulator…” above, "
                         "which does that and makes it survive the next "
                         "restart.")
        # the root offer (PAD-659) waits on these facts; the runtime state
        # usually came first, with the status poll
        self._runtime_apply(self._rt_last)
        if rig.setup_settled(facts):
            self.set(setup_btn=False, setup_msg="")
            return
        self.set(setup_msg=rig.setup_notice(facts,
                                            can_fix=sys.platform == "win32"),
                 setup_btn=bool(sys.platform == "win32"
                                and rig.setup_fixable(facts)))

    @rpc
    def setup_fix(self):
        """“Set up emulator…”: the consent lists every change exactly."""
        if self._setup_fixing:
            return False
        if sys.platform == "darwin":
            return self._setup_fix_darwin()
        if sys.platform != "win32":
            return False
        steps = rig.setup_fix_steps(self._setup or {})
        if not steps:
            return False
        if not compat.messagebox.askyesno(
                "Set up the emulator",
                "This will change your WSL installation:\n\n"
                + "\n\n".join("  •  " + s for s in steps)
                + "\n\nIt runs as root inside WSL, which needs no password. "
                  "Nothing on the Windows side is touched, and nothing is "
                  "removed.\n\nGo ahead?"):
            return False
        self._setup_fixing = True
        self.set(setup_enabled=False, setup_label="Setting up…")

        def run():
            result = ""
            restart = False
            criu = ""
            try:
                cmd = self._cmd_root("setupfix.sh")
                self._log("[emulate] %s" % " ".join(cmd))
                proc = self._popen(cmd, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT)
                for raw in proc.stdout:
                    line = raw.decode("utf-8", "replace").rstrip()
                    if line.startswith("result="):
                        result = line.split("=", 1)[1]
                    elif line.startswith("extras_criu="):
                        criu = line.split("=", 1)[1]
                    elif line == "needs_restart=1":
                        restart = True
                    if line:
                        self._log("[emulate] " + line)
                proc.wait(timeout=60)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] setup failed: %s" % exc)
            if result == "ok":
                self._log("[emulate] this PC can run the emulator now.")
                if restart and runtime.distro_for("spike2"):
                    self._log("[emulate] the ARM handler is registered for as "
                              "long as WSL stays up. The app's own Linux does "
                              "not run systemd, so after a full WSL restart "
                              "(or a reboot) press this button again — it "
                              "takes a moment and nothing else is affected.")
                elif restart:
                    self._log("[emulate] systemd was turned on for WSL so the "
                              "ARM handler survives a restart; it takes effect "
                              "the next time WSL starts, and nothing needs "
                              "restarting now.")
            elif result == "nocandidate":
                self._log("[emulate] setup cannot finish on this WSL "
                          "installation: the package it needs is not offered "
                          "by any of that Linux's package sources, so trying "
                          "again will say the same thing.")
            elif result == "readonly":
                self._log("[emulate] setup did not run: WSL's disk has gone "
                          "read-only (see above). Free space on the Windows "
                          "drive, restart WSL, then press this button again.")
            else:
                self._log("[emulate] setup did not finish — the emulator will "
                          "probably still fail to start.")
            if criu == "ok":
                self._log("[emulate] criu was built and installed, so save "
                          "states work from the next title you start.")
            elif criu == "failed":
                self._log("[emulate] criu could not be built — see above. "
                          "Everything else is set up: titles start and run, "
                          "and only the Save/Load state buttons stay off.")
            self._setup_fixing = False
            self._post(self._setup_recheck)

        self._thread(run)
        return True

    def _setup_fix_darwin(self):
        plan = rig.engine_setup_plan(self._docker_cli)
        if not plan:
            self._docker_download()
            return True
        if not compat.messagebox.askyesno(
                "Set up the emulator",
                "This Mac needs a container engine before it can emulate. "
                "This will:\n\n"
                + "\n\n".join("  •  " + s for s in plan["steps"])
                + "\n\nIt runs here, in this window, and you can watch it in "
                  "the log below. Nothing is removed.\n\nGo ahead?"):
            return False
        self.log("[emulate] setting up a container engine with %s"
                 % plan["manager"])
        self._run_engine_setup([
            ("installing " + plan["label"], plan["install"], plan["admin"]),
            ("starting Colima", self._colima_argv, False),
        ])
        return True

    @staticmethod
    def _colima_argv():
        # /Volumes too, from the first start: the Multi-boot tab's ISOs live
        # on other disks as often as not (PAD-903).
        # and sized to this Mac (PAD-1109): Colima's own 2 CPUs starved the
        # game's renderer and lumped its sound
        colima = rig.which_tool("colima")
        return (rig.colima_start_argv(colima, resources=rig.colima_resource_args())
                if colima else None)

    def _setup_recheck(self):
        self.set(setup_enabled=True, setup_label="Set up emulator…",
                 docker_enabled=True)
        if sys.platform == "darwin":
            self._docker_check()
        else:
            self._setup_check()

    # ------------------------------------------------------------------
    # the app's own Linux (core.runtime)
    # ------------------------------------------------------------------
    def _runtime_apply(self, rt):
        if rt is None:
            return
        self._rt_last = rt
        state, detail = rt
        ui = rig._runtime_ui
        if (state == "absent" and ui.can_install()
                and (self._setup or {}).get("user") == "root"):
            # PAD-659: this PC's own WSL logs in as root (the app's own
            # installer leaves Ubuntu that way), so its game window is
            # black; the app's Linux has an ordinary user and is one button.
            text = ui.root_notice()
            self.set(rt_msg=text, rt_btn=True, rt_label=ui.INSTALL_LABEL)
            if not self._rt_noted:
                self._rt_noted = True
                self.log("[emulate] " + " ".join(text.split()))
            return
        if state not in ui.UNPROMPTED and state != "foreign":
            self.set(rt_btn=False, rt_msg="")
            return
        text = ui.notice(state, detail)
        self.set(rt_msg=text, rt_label="Update emulator Linux…",
                 rt_btn=bool(state in ui.UNPROMPTED and ui.can_install()))
        if not self._rt_noted:
            self._rt_noted = True
            self.log("[emulate] " + " ".join(text.split()))

    @rpc
    def runtime_fix(self):
        """“Update emulator Linux…”."""
        if self._proc is not None or self._last_up or self._starting:
            self.log("[emulate] the emulator is running — stop it first.")
            return False
        if no_rig():
            self.log("[emulate] " + NO_RIG_TEXT)
            return False
        self.set(rt_enabled=False, rt_label=(
            "Installing…" if self.get("rt_label") == rig._runtime_ui.INSTALL_LABEL
            else "Updating…"))
        self._rt_pct = -10
        say = lambda m: self._log("[emulate] %s" % m)       # noqa: E731

        def ask():
            # runtime_prompt's ONE wording (it names the save states),
            # asked on the page through compat.messagebox
            return self._ask_before_replacing()

        def work():
            try:
                state = rig._runtime_ui.ensure(
                    say=say, progress=self._runtime_progress, ask=ask,
                    on_blocked=lambda exc: self._post(
                        self._offer_from_file, exc))
                if state == "ready":
                    self._ensure_data_disk()
                    # the setup facts were the old distro's (a root login,
                    # PAD-659): ask the one the emulator runs in now
                    self._post(self._setup_recheck)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] %s" % exc)
            finally:
                self._rt_noted = False
                runtime.invalidate()
                self._post(lambda: self.set(rt_enabled=True))

        self._thread(work)
        return True

    def _ask_before_replacing(self):
        """``_runtime_ui.ask_before_replacing`` on the UI loop, from any
        thread: the one consent that names the save states."""
        return bool(self.ctx.loop.call(rig._runtime_ui.ask_before_replacing))

    def _offer_from_file(self, exc):
        """``_runtime_ui.offer_from_file`` with its install on a worker.

        Not called directly: that one runs ``runtime.install`` (a 370 MB
        import) and ``runtime.status`` on the calling thread, which is the UI
        loop here.  The replace question is ``_runtime_ui``'s own; the
        from-a-file question is ``rig.from_file_question`` (the same
        sentence)."""
        title, message, pick_title, filename = rig.from_file_question(exc)
        if not compat.messagebox.askyesno(title, message):
            return
        path = compat.filedialog.askopenfilename(title=pick_title,
                                                 initialfile=filename)
        if not path:
            return
        say = lambda m: self._log("[emulate] %s" % m)       # noqa: E731

        def work():
            try:
                # status() can run wsl.exe: asked here, off the loop
                replace = (self._ask_before_replacing()
                           if runtime.status()[0] != "absent" else False)
                runtime.install(log=say, source=path, replace=replace)
            except Exception as e:                       # noqa: BLE001
                say(str(e))

        self._thread(work)

    def _runtime_progress(self, done, total):
        if not total:
            return
        pct = int(done * 100 / total)
        if pct >= self._rt_pct + 10:
            self._rt_pct = pct
            self._log("[emulate] downloading… %d%% of %d MB"
                      % (pct, total // (1024 * 1024)))

    def _reattach_data_disk(self):
        if not runtime.wsl_distro():
            return
        d = runtime.wsl_distro()
        self._reattach_card_store(d)
        self._ensure_cache_disk(d)
        if not rigdata.exists():
            return
        try:
            if rigdata.attached(d):
                return
            self._log("[emulate] the emulator's work disk came unattached "
                      "(a WSL restart does that); attaching it again.")
            rigdata.attach(d)
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] could not re-attach the work disk (%s). The "
                      "emulator will keep its work inside the Linux instead."
                      % exc)

    def _reattach_card_store(self, d):
        # the shared card cache (PAD-651): without it a run copies its card
        # off D: again, which is slow but not wrong - so a failure is a line
        # in the log, never a refusal
        try:
            if rigdata.cards_exists() and not rigdata.cards_attached(d):
                self._log("[emulate] the Spike 2 card store came unattached "
                          "(a WSL restart does that); attaching it again.")
                rigdata.attach_cards(d)
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] could not attach the card store (%s); cards "
                      "are copied into the runtime's own cache instead." % exc)

    # the user's card cache on a disk of its own (PAD-1459) ---------------
    def _cache_disk_size(self):
        """The new disk's maximum, from the cache it is replacing: its limit,
        or what it holds when that is more."""
        try:
            out = self._run(self._cmd("cardmount.sh", "--cache-list"),
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=60)
            meta = rig.parse_cache_meta(out.stdout.decode("utf-8", "replace"))
        except Exception:                                # noqa: BLE001
            meta = None
        if not meta:
            return rigdata.cache_disk_size_gb()
        return rigdata.cache_disk_size_gb(
            meta["limit_gb"],
            -(-(meta["used_kb"] - meta.get("sounds_kb", 0)) // 1048576))

    def _ensure_cache_disk(self, d):
        """Make (once) and attach the card cache's own disk, then bring the
        old cache over in the background. Never on a machine with the card
        store, and never a refusal: without it cards are cached inside
        Linux, as they always were."""
        if sys.platform != "win32" or rigdata.cards_exists():
            return
        try:
            size = 0 if rigdata.cache_disk_exists() else self._cache_disk_size()
            mkfs = ["bash", "%s/cachedisk.sh" % rig.wsl_path(rig.rig_dir()),
                    "mkfs"]
            if rigdata.ensure_cache_disk(
                    d, mkfs, size_gb=size,
                    log=lambda m: self._log("[emulate] %s" % m)):
                self._cache_move_later()
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] could not set up the card cache's own disk "
                      "(%s); cards are cached inside Linux as before." % exc)

    def _cache_move_later(self):
        """``cachedisk.sh move`` in the background: the old cache onto the
        disk, once. It switches only when nothing uses the old cache, so a
        Start runs it (a new user: an empty cache, done in a moment) and
        every Stop runs it again until it has moved (a copy already made is
        not made twice)."""
        if sys.platform != "win32" or getattr(self, "_cache_moved", False) \
                or getattr(self, "_cache_moving", False) \
                or not rigdata.cache_disk_exists() or rigdata.cards_exists():
            return
        self._cache_moving = True

        def work():
            try:
                out = self._run(rig.rig_cmd_root("cachedisk.sh", "move"),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=6 * 3600)
                for line in out.stdout.decode("utf-8", "replace").splitlines():
                    p = line.split()
                    if line.startswith("moved ") and len(p) >= 3:
                        self._cache_moved = True
                        if p[1].isdigit() and int(p[1]):
                            self._log(
                                "[emulate] the Spike 2 card cache (%s card%s, "
                                "%s) is on its own disk now; identical blocks "
                                "are stored once." % (
                                    p[1], "" if p[1] == "1" else "s",
                                    rig.human_size(int(p[2]))
                                    if p[2].isdigit() else p[2]))
                    elif line.startswith("[cachedisk]"):
                        self._log("[emulate] " + line[len("[cachedisk] "):])
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] the card cache move did not run (%s); "
                          "it is tried again after the next Stop." % exc)
            finally:
                self._cache_moving = False

        self._thread(work)

    def _ensure_data_disk(self):
        d = runtime.wsl_distro()
        if not d:
            return
        self._reattach_card_store(d)
        try:
            if rigdata.ensure(d, log=lambda m: self._log("[emulate] %s" % m)):
                free = rigdata.free_bytes(d)
                if free and free < rigdata.LOW_SPACE_BYTES:
                    self._log("[emulate] the emulator's data disk is nearly "
                              "full (%.1f GB free)." % (free / 1073741824.0))
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] could not set aside the work disk (%s); the "
                      "emulator will keep its work inside the Linux instead."
                      % exc)

    # ------------------------------------------------------------------
    # save states (item 13): always on
    # ------------------------------------------------------------------
    @rpc
    def slots_refresh(self):
        if not _slots_here():
            return False

        def run():
            rows, total, free, pics = [], None, None, {}
            try:
                r = self._run(self._slots_cmd("list"), capture_output=True, timeout=30)
                for ln in (r.stdout or b"").decode("utf8",
                                                   "replace").splitlines():
                    p = ln.split("|")
                    if p[0] == "slot" and len(p) >= 6:
                        rows.append(p[1:6])
                    elif p[0] == "pic" and len(p) >= 4:
                        pics[p[1]] = save_slots.keep_pic(p[2], p[3])
                    elif p[0] == "total" and len(p) > 1:
                        total = int(p[1] or 0)
                    elif p[0] == "free" and len(p) > 1:
                        free = int(p[1] or 0)
            except Exception:                            # noqa: BLE001
                pass
            save_slots.prune_pics()

            def apply():
                self._slots_rows = rows
                self._slot_pics = pics
                self._slots_total = total
                self._slots_free = free
                self._slots_paint()
            self._post(apply)

        self._thread(run)
        return True

    def _slots_cmd(self, *args):
        """slots.sh ARGS on the save states of the card's kind: a Spike 3
        card's are the Spike 3 rig's (PAD-1147), kept the same way."""
        if self._spike3 is True:
            cmd = rig.spike3_slots_cmd(*args)
            if cmd:
                return cmd
        return self._cmd_root("slots.sh", *args)

    def _slots_paint(self):
        rows = self._slots_rows
        if rows is None:
            return
        game_now = self._card_game()
        out = []
        by_iid = {}
        shown = hidden = 0
        for name, size, game, label, mtime in rows:
            if game_now and game and game != game_now:
                hidden += 1
                continue
            shown += 1
            try:
                when = time.strftime("%b %d %H:%M",
                                     time.localtime(int(mtime)))
            except (ValueError, OverflowError, OSError):
                when = "?"
            row = {"iid": name, "slot": name.rsplit("/", 1)[-1],
                   "name": label or "", "game": game,
                   "size": rig.human(size), "saved": when, "at": mtime,
                   "pic": self._slot_pics.get(name)}
            by_iid[name] = row
            out.append(row)
        self._slot_by_iid = by_iid
        if self._slot_sel not in by_iid:
            self._slot_sel = None
        mac = sys.platform == "darwin"
        wsl = sys.platform == "win32"       # a Linux desktop has no WSL (PAD-871)
        if self._slots_total is None:
            summary = ("Could not read the slots - is Docker running?" if mac
                       else "Could not read the slots - is WSL up?" if wsl
                       else "Could not read the slots.")
        else:
            bits = []
            if game_now:
                bits.append("%d slot%s for %s" % (
                    shown, "" if shown == 1 else "s", game_now))
                if hidden:
                    bits.append("%d for other game%s hidden" % (
                        hidden, "" if hidden == 1 else "s"))
            else:
                bits.append("%d slot%s" % (shown, "" if shown == 1 else "s"))
            bits.append("all slots %s" % rig.human(self._slots_total))
            bits.append(("free on the WSL disk: %s" if wsl else
                         "free on the emulator's disk: %s")
                        % rig.human(self._slots_free))
            summary = " · ".join(bits)
        # "No save states" only after a read that answered (a failed read
        # says so in the summary and claims nothing about the slots)
        self.set(slots=out, slot_sel=self._slot_sel, slots_sum=summary,
                 slots_read=self._slots_total is not None)

    @rpc
    def select_slot(self, iid):
        self._slot_sel = iid if iid in self._slot_by_iid else None
        self.set(slot_sel=self._slot_sel)
        return self._slot_sel is not None

    def _slot_selected(self):
        return self._slot_sel if self._slot_sel in self._slot_by_iid else None

    @rpc
    def slot_launch(self):
        slot = self._slot_selected()
        if not slot:
            self.set(slots_sum="Pick a slot to launch first.")
            return False
        slot_game = str(self._slot_by_iid[slot].get("game") or "")
        game_now = self._card_game()
        if slot_game and game_now and slot_game != game_now:
            self.set(slots_sum="That save is for %s - pick that title's card "
                               "first." % slot_game)
            return False
        if self._loading or self._starting or self._stopping:
            return False
        if self._spike3 is True:
            return self._s3_slot_launch(slot)
        if self._last_up:
            self._slot_load(slot)
            return True
        self._launch_slot = slot
        self.log("[emulate] will load slot '%s' once the game is up" % slot)
        serial = self._launch_serial
        self.start()
        if self._launch_serial == serial:   # start refused (bad path, busy)
            self._launch_slot = None
        return True

    def _s3_slot_launch(self, slot):
        """Launch on a Spike 3 card (PAD-1147): into the run that is up, or
        a new run that starts from the save instead of booting."""
        if self._proc is not None and self._s3_slot:
            cmd = rig.spike3_load_cmd(self._s3_slot, slot.rsplit("/", 1)[-1])
            if not cmd:
                return False
            self._loading = True
            self._set("state", "Loading save…")
            self.log("[emulate] loading slot '%s'" % slot)

            def run():
                try:
                    r = self._run(cmd, capture_output=True, timeout=240)
                    lines = [ln.strip() for ln in (r.stdout or b"").decode(
                        "utf8", "replace").splitlines() if ln.strip()]
                except Exception:                        # noqa: BLE001
                    lines = ["the load did not run"]
                for ln in lines[-6:]:
                    self._log("[emulate] " + ln)

                def done():
                    self._loading = False
                    if self._s3_label:
                        self._set("state", self._s3_label)
                self._post(done)

            self._thread(run)
            return True
        self._s3_restore = slot
        self.log("[emulate] starting from slot '%s'" % slot)
        self.start()
        if not self._starting and self._proc is None:   # start refused
            self._s3_restore = None
        return True

    def _slot_load(self, slot):
        if self._stopping:
            return
        self._loading = True
        # the restored guest replaces the rig's run, and is this app's to stop
        # on quit (shutdown_sync)
        self._started_here = True
        self._set("state", "Loading save…")
        self.log("[emulate] loading slot '%s'" % slot)

        def run():
            try:
                r = self._run(self._load_cmd(slot), capture_output=True,
                              timeout=240)
                lines = [ln.strip() for ln in
                         (r.stdout or b"").decode("utf8",
                                                  "replace").splitlines()
                         + (r.stderr or b"").decode("utf8",
                                                    "replace").splitlines()
                         if ln.strip()]
            except Exception:                            # noqa: BLE001
                lines = ["loadgame.sh did not run"]
            for ln in lines[-12:]:
                self._log("[emulate] " + ln)

            def done():
                self._loading = False
            self._post(done)

        self._thread(run)

    @rpc
    def slot_rename_begin(self):
        slot = self._slot_selected()
        if not slot:
            self.set(slots_sum="Pick a slot to rename first.")
            return False
        self.set(rename={"slot": slot,
                         "value": self._slot_by_iid[slot].get("name") or ""})
        return True

    @rpc
    def slot_rename(self, text):
        ren = self.get("rename")
        self.set(rename=None)
        if not ren:
            return False
        ok = ("abcdefghijklmnopqrstuvwxyz"
              "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _.()!-")
        label = "".join(ch for ch in str(text or "") if ch in ok).strip()[:40]
        self._slot_cmd(["label", ren["slot"]] + ([label] if label else []))
        return True

    @rpc
    def slot_rename_cancel(self):
        self.set(rename=None)
        return True

    @rpc
    def slot_delete(self):
        slot = self._slot_selected()
        if not slot:
            self.set(slots_sum="Pick a slot to delete first.")
            return False
        size = " (%s)" % self._slot_by_iid[slot].get("size", "")
        if not compat.messagebox.askyesno(
                "Delete save state",
                "Delete slot '%s'%s?\n\nThe saved game in it is gone for "
                "good." % (slot, size)):
            return False
        self._slot_cmd(["delete", slot])
        return True

    def _slot_cmd(self, args):
        self.set(slots_enabled=False)

        def run():
            out = ""
            try:
                r = self._run(self._slots_cmd(*args),
                              capture_output=True, timeout=60)
                out = (r.stdout or b"").decode("utf8", "replace").strip()
            except Exception:                            # noqa: BLE001
                out = "slots.sh did not run"
            if out:
                self._log("[emulate] %s" % out.splitlines()[-1])

            def apply():
                self.set(slots_enabled=True)
                self.slots_refresh()
            self._post(apply)

        self._thread(run)

    # ------------------------------------------------------------------
    # the card cache manager (item 77)
    # ------------------------------------------------------------------
    #: What deleting means, under the table (PAD-739: the window must say
    #: what goes, what it costs and what never goes).
    _CACHE_HINT = ("Only the copy goes: a deleted card is copied again from "
                   "its image the next time it boots (a minute or two a "
                   "card, longer off a slow drive). Your images, projects, "
                   "edits, overrides, settings and high scores are never in "
                   "the cache.")
    #: The limit choices, GB (0 = none).
    _CACHE_LIMITS = (32, 64, 128, 256, 0)

    @rpc
    def open_cache(self):
        if not rig.rig_available():
            self._hint("No emulator rig on this machine — there is no card "
                       "cache to manage.")
            return False
        if self._cache_open:
            return True
        self._cache_open = True
        self._cache_sel = []
        self.set(cache={"head": "Reading the cache…", "rows": [],
                        "sel": [], "busy": True, "hint": self._CACHE_HINT,
                        "note": "", "limit": None, "limits": [],
                        "sel_text": "", "unused": 0})
        self.cache_refresh()
        return True

    def _cache_patch(self, **kw):
        cur = self.get("cache")
        if not cur or not self._cache_open:
            return
        cur = dict(cur)
        cur.update(kw)
        self.set(cache=cur)

    @rpc
    def cache_close(self):
        self._cache_open = False
        self.set(cache=None)
        return True

    @rpc
    def cache_refresh(self, hint=None):
        if not self._cache_open:
            return False
        self._cache_patch(head="Reading the cache…", busy=True, sel=[],
                          sel_text="")
        self._cache_sel = []

        def run():
            try:
                out = self._run(self._cmd("cardmount.sh", "--cache-list"),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=60)
                text = out.stdout.decode("utf-8", "replace")
            except Exception:                            # noqa: BLE001
                text = ""
            result = (rig.parse_cache_list(text), rig.parse_cache_meta(text))
            self._post(self._cache_show, result, hint)

        self._thread(run)
        return True

    #: The Source column, by cardmount.sh's source state.
    _CACHE_SOURCE = {
        "ok": "Image found",
        "changed": "Image rebuilt since: copy never used again",
        "gone": "Image deleted or renamed",
        "lost": "Image deleted: this may be the only copy left",
        "unreachable": "Image's drive not attached",
        "": "",
    }

    def _cache_row(self, e, now):
        why = rig.cache_unused(e, now)
        if e.get("leftover"):
            source, booted = "Unfinished copy", "—"
        else:
            source = self._CACHE_SOURCE.get(e.get("source") or "", "")
            if e.get("pinned"):
                source = "Library: always kept"
            if e.get("boot"):
                booted = rig.cache_boot_text(e["boot"])
            elif e.get("copied"):
                # no boot recorded: the copy's own date, which is when it was
                # copied, not when it was used - said so, not passed off
                booted = "copied " + rig.cache_boot_text(e["copied"])
            else:
                booted = "never"
        use = {"mounted": "In use", "copying": "Copying"}.get(
            e.get("use") or "", "")
        return {"label": e["label"], "size": rig.human_size(e["real_kb"]),
                "booted": booted, "source": source, "use": use,
                "src": e.get("src") or "", "why": why,
                "locked": bool(use)}

    def _cache_show(self, result, hint=None):
        if not self._cache_open:
            return
        (entries, disk), meta = result
        now = time.time()
        self._cache_entries = {e["label"]: e for e in entries}
        self._cache_meta = meta
        rows = [self._cache_row(e, now) for e in entries]
        total = sum(e["real_kb"] for e in entries)
        # sounds kept for faster extracts count under the limit too (PAD-2326)
        sounds = meta.get("sounds_kb", 0) if meta else 0
        if meta:
            sound_store.note_limit(meta["limit_gb"])
        unused = [e for e in entries if rig.cache_unused(e, now)]
        bits = []
        if entries and meta and meta.get("kind") == "disk" \
                and meta["used_kb"] - sounds < total:
            # the cache's own disk (PAD-1459): its cards share identical
            # blocks, so what they hold together is the disk's real use,
            # less than their sizes added up
            bits.append("%d cached card%s — %s on disk (%s of cards: "
                        "identical blocks are stored once)" % (
                            len(entries), "" if len(entries) == 1 else "s",
                            rig.human_size(meta["used_kb"] - sounds),
                            rig.human_size(total)))
        elif entries:
            bits.append("%d cached card%s — %s on disk" % (
                len(entries), "" if len(entries) == 1 else "s",
                rig.human_size(total)))
        else:
            bits.append("The card cache is empty — cards land here on their "
                        "first boot.")
        if meta and meta.get("limit_gb"):
            if meta["used_kb"] > meta["limit_gb"] * 1048576:
                bits.append("over its %d GB limit: the next card copied "
                            "trims it" % meta["limit_gb"])
            else:
                bits.append("kept under %d GB" % meta["limit_gb"])
        elif meta:
            bits.append("no size limit")
        if sounds:
            bits.append("%s of sounds kept for faster extracts%s" % (
                rig.human_size(sounds),
                " (counts toward the limit)" if meta.get("limit_gb") else ""))
        if disk:
            bits.append("%s free of %s (%s)" % (
                rig.human_size(disk[0]), rig.human_size(disk[1]),
                "the cache's own disk" if meta and meta.get("kind") == "disk"
                else "WSL disk"))
        if unused:
            bits.append("%d unused (%s)" % (
                len(unused), rig.human_size(sum(e["real_kb"]
                                                for e in unused))))
        note = ("Deleting frees the space inside WSL at once. The disk file "
                "that holds it on Windows does not shrink by itself: "
                "Settings ▸ Manage disk space ▸ Reclaim space to Windows… "
                "hands it back (it shuts WSL down and needs Administrator), "
                "and the next cards copied reuse the space either way.")
        limit = None
        limits = []
        if meta:
            limit = meta["limit_gb"]
            opts = list(self._CACHE_LIMITS)
            if limit not in opts:
                opts.insert(0, limit)
            limits = [{"gb": g, "text": ("No limit" if not g else
                                         "%d GB" % g)} for g in opts]
        self._cache_patch(head=" · ".join(bits), rows=rows, busy=False,
                          sel=[], sel_text="", note=note, limit=limit,
                          limits=limits, store=bool(meta and meta["store"]),
                          unused=len(unused),
                          hint=hint or self._CACHE_HINT)

    def _cache_sel_text(self):
        es = [self._cache_entries[l] for l in self._cache_sel
              if l in self._cache_entries]
        if not es:
            return ""
        return "%d selected — frees about %s" % (
            len(es), rig.human_size(sum(e["real_kb"] for e in es)))

    @rpc
    def cache_select(self, labels):
        self._cache_sel = [l for l in (labels or [])
                           if l in self._cache_entries]
        self._cache_patch(sel=list(self._cache_sel),
                          sel_text=self._cache_sel_text())
        return len(self._cache_sel)

    @rpc
    def cache_select_unused(self):
        """Select every entry that is safe to delete without being missed:
        an unfinished copy, an image rebuilt, deleted or renamed since, or
        not used for 30 days - never one in use or the library's."""
        now = time.time()
        return self.cache_select([l for l, e in self._cache_entries.items()
                                  if rig.cache_unused(e, now)])

    @rpc
    def cache_set_limit(self, gb):
        """Keep the cache under *gb* GB (0 = no limit).  The rig saves it
        beside the cache - every run, sweep and copier reads it there - and
        evicts down to it now by its own rule: dead entries first, then the
        least recently booted; never one in use, being copied or the
        library's."""
        try:
            gb = max(0, int(gb))
        except (TypeError, ValueError):
            return False
        if not self._cache_open:
            return False
        cur = self.get("cache") or {}
        if gb and cur.get("limit") is not None and (
                not cur.get("limit") or gb < cur["limit"]):
            used = sum(e["real_kb"] for e in self._cache_entries.values())
            if used > gb * 1048576 and not compat.messagebox.askyesno(
                    "Card cache limit",
                    "The cache holds %s. Keeping it under %d GB deletes the "
                    "least recently booted cards now (cards whose image "
                    "changed go first; cards in use and the library's are "
                    "kept).\n\nEach re-copies on its next boot. Go ahead?"
                    % (rig.human_size(used), gb)):
                self._cache_patch(limit=cur.get("limit"))
                return False
        self._cache_patch(busy=True, hint="Setting the limit…")

        def run():
            # the kept sounds down to their share first: fewer cards go
            sound_store.note_limit(gb)
            try:
                out = self._run(self._cmd("cardmount.sh", "--cache-limit",
                                          str(gb)),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=600)
                for line in out.stdout.decode("utf-8",
                                              "replace").splitlines():
                    self._log("[emulate] " + line)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] cache limit failed: %s" % exc)
            self._post(self.cache_refresh)

        self._thread(run)
        return True

    @rpc
    def cache_delete(self):
        labels = list(self._cache_sel)
        if not self._cache_open or not labels:
            return False
        # a card a running emulator reads, or one being copied, is never
        # deleted from here (the rig refuses as well)
        locked = [l for l in labels
                  if self._cache_entries.get(l, {}).get("use")]
        labels = [l for l in labels if l not in locked]
        if not labels:
            compat.messagebox.showinfo(
                "Delete cached cards",
                "The selected card%s in use by a running emulator or being "
                "copied, so %s kept. Stop the emulator first."
                % (" is" if len(locked) == 1 else "s are",
                   "it is" if len(locked) == 1 else "they are"))
            return False
        es = [self._cache_entries.get(l, {}) for l in labels]
        freed = sum(e.get("real_kb", 0) for e in es)
        msg = ("Delete %d cached card%s, freeing about %s inside WSL?\n\n"
               "Each is copied again from its image the next time it boots "
               "(a minute or two a card). The images themselves, your "
               "projects, edits and overrides are not touched."
               % (len(labels), "" if len(labels) == 1 else "s",
                  rig.human_size(freed)))
        gone = [e for e in es if e.get("source") in ("gone", "unreachable")]
        if gone:
            msg += ("\n\n%d of them %s an image that is not on this PC now "
                    "(deleted, renamed, or on a drive not attached): that "
                    "card cannot boot again until its image is back."
                    % (len(gone), "is a copy of" if len(gone) == 1
                       else "are copies of"))
        if locked:
            msg += ("\n\n%d selected card%s in use and will be kept."
                    % (len(locked), " is" if len(locked) == 1 else "s are"))
        if not compat.messagebox.askyesno("Delete cached cards", msg):
            return False
        self._cache_patch(busy=True, hint="Deleting…")

        def run():
            failed = []
            for label in labels:
                try:
                    out = self._run(
                        self._cmd("cardmount.sh", "--cache-drop", label),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        timeout=60)
                    text = out.stdout.decode("utf-8", "replace")
                    for line in text.splitlines():
                        self._log("[emulate] " + line)
                    if out.returncode:
                        lines = [x for x in text.splitlines() if x.strip()]
                        failed.append((label, (lines[-1] if lines else
                                               "exit %d" % out.returncode)
                                       .replace("[card] ", "")))
                except Exception as exc:                 # noqa: BLE001
                    self._log("[emulate] cache drop %s failed: %s"
                              % (label, exc))
                    failed.append((label, str(exc)))
            if failed:
                hint = ("Deleted %d of %d. Not deleted: %s"
                        % (len(labels) - len(failed), len(labels),
                           "; ".join("%s (%s)" % f for f in failed[:3])
                           + (" and %d more" % (len(failed) - 3)
                              if len(failed) > 3 else "")))
            else:
                hint = ("Deleted %d cached card%s, about %s freed inside WSL."
                        % (len(labels), "" if len(labels) == 1 else "s",
                           rig.human_size(freed)))
                # PAD-739: a user deleted 120 GB this way and saw nothing
                # change on his drive - the disk file has to be compacted
                from ..emu_cache import on_distro_disk
                if on_distro_disk(self._cache_meta):
                    hint += (" Windows gets the space back when you use "
                             "Reclaim space to Windows in Settings ▸ Manage "
                             "disk space.")
            self._post(self.cache_refresh, hint)

        self._thread(run)
        return True

    # ------------------------------------------------------------------
    # preparing the run: source, overrides, a caller's preparation
    # ------------------------------------------------------------------
    def _source_env(self):
        path = self._card()
        if not path:
            self._hint("Pick a card image first — the one on the Extract tab, "
                       "the one Write builds, or any other Spike 2 card.")
            return None
        if not os.path.isfile(path):
            self._hint("No such image: %s" % path)
            return None
        return self._card_env(path)

    def _card_env(self, path):
        env = ["PAD_CARD=%s" % rig.wsl_path(path)]
        if not self._topper_var.get():
            env.append("PAD_TOPPER=0")
        if self.emulate_launch_hold_var.get():
            env.append("PAD_LAUNCH_HOLD=1")     # PAD-1487
        if not self.emulate_rewind_var.get():
            env.append("PAD_REWIND=0")          # PAD-2547
        return env

    def _prepare_overrides(self, card, assets, selector=False):
        """The override set (see :meth:`_prepare_overrides_inner`), with the
        color profile held off for its staging and build when the "stock
        colours" tick asks (PAD-305)."""
        from ...core import colour_profile
        stock = False
        try:
            stock = bool(self.emulate_colour_stock_var.get())
        except Exception:                                # noqa: BLE001
            pass
        if stock and colour_profile.for_project(assets) is not None:
            self._log("[emulate] stock colors: your color profile is left "
                      "out of this run")
        # The Machine screen is not drawn by the set's game program any more
        # (PAD-389 did): the emulator's window draws it (_screen_env, PAD-408).
        with colour_profile.forced(False if stock else None):
            return self._prepare_overrides_inner(card, assets,
                                                 selector=selector)

    def _machine_screen_on(self):
        """PAD-389: is "Show it through the machine's screen" ticked?"""
        try:
            return bool(self.emulate_machine_screen_var.get())
        except Exception:                                # noqa: BLE001
            return False

    def _on_machine_screen(self):
        """The tick flipped: a running game takes it at its next Start (the
        renderer builds its window shader once, PAD-408)."""
        up = bool(self._last_up) and not self._starting and not self._stopping
        self.set(screen_live="Takes effect when you Start the game again."
                 if up else "")

    def _screen_env(self):
        """PAD-408 (DragonRR): ``["PAD_SCREEN_GLSL=<file>"]`` when "Show it
        through the machine's screen" is ticked, else ``[]``.

        The emulator's window renderer (tools/spike2_emu/padglhost.c) draws
        every frame of the game's screen through the project's Machine
        screen, the one the Scenes preview uses.  PAD-389 put the screen in
        the game program's shaders instead, which needed "Apply my replaced
        assets" and could not go on a card PAD had already written (PAD-406):
        this needs neither, and changes nothing on the card."""
        if not self._machine_screen_on():
            return []
        from ...core import colour_profile
        from ...plugins.stern import shader_profile
        assets = self._assets()
        if not assets or not os.path.isdir(assets):
            self._log("[emulate] \"Show it through the machine's screen\" "
                      "needs a project (the Assets folder): its Machine "
                      "screen is set on the Color profile tab. This run shows "
                      "the card's own colors.")
            return []
        try:
            screen = colour_profile.screen_shown(assets)[0]
            glsl = shader_profile.screen_glsl(screen)
        except Exception as exc:                         # noqa: BLE001
            self._log("[emulate] the Machine screen could not be read (%s); "
                      "this run shows the card's own colors." % exc)
            return []
        if not glsl:
            self._log("[emulate] your Machine screen changes nothing, so the "
                      "game shows the card's own colors.")
            return []
        path = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                            "machine_screen.glsl")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="ascii", newline="\n") as f:
                f.write(glsl)
        except OSError as exc:
            self._log("[emulate] the Machine screen could not be handed to "
                      "the emulator (%s); this run shows the card's own "
                      "colors." % exc)
            return []
        self._log("[emulate] the game window is drawn through your Machine "
                  "screen (%s), as the machine's own screen will show it. "
                  "Only the emulator does this: the card is not changed."
                  % screen.label())
        return ["PAD_SCREEN_GLSL=%s" % rig.wsl_path(path)]

    def _prepare_overrides_inner(self, card, assets, selector=False):
        from ...core.checksums import read_checksums
        from ...plugins.stern import engine as stern_engine
        from ...core.ssh_card import guard_flash
        from ...core.card_extras import ExtrasError
        try:
            guard_flash(assets, card)
        except ExtrasError as e:
            self._overrides_refuse(str(e))
            return None
        if not os.path.isdir(assets):
            self._overrides_refuse(
                "There is no assets folder to apply: %s" % (assets or "(none)"))
            return None
        if not read_checksums(assets):
            self._overrides_refuse(
                "%s has no .checksums.md5 baseline, so nothing there can be "
                "told apart from the card's own assets. Re-extract the card "
                "and the edits you make in the new folder can be run here."
                % assets)
            return None
        if self._stage_fn() is not None and not self._stage_pending(assets):
            return None
        if selector:
            self._log(rig.MULTI_IMAGE_NOTE)
        picked = card
        card, note = rig.override_base_card(card, assets,
                                            stern_engine.card_title_index)
        if note:
            self._log("[emulate] " + note)
        self._colour_src = (card, picked)
        out = rig.overrides_dir()
        fp = rig.assets_fingerprint(assets)
        manifest = stern_engine.read_override_manifest(out)
        scenes_on = self._scene_edits_on()
        left = self._leave_out()
        why = rig.overrides_reason(manifest, card, assets, fp, run_card=picked,
                                   scene_edits=scenes_on, left_out=left)
        if not why:
            why = rig.preview_modes_reason(manifest, assets)
        if not why:
            self._log("[emulate] your edits are unchanged since the override "
                      "set in %s was built — reusing it" % out)
            return self._live_ready(assets, out, self._with_override_modes(
                out, ["PAD_OVERRIDE_DIR=%s" % rig.wsl_path(out)]))
        self._log("[emulate] preparing your edits (%s)" % why)
        # PAD-863: a set laid down whole is the long wait; say so up front
        head = "Preparing your edits"
        if not stern_engine.override_set_kept(out, card):
            self._log(rig.FIRST_SET_NOTE)
            head = rig.FIRST_SET_WORDS
        self._preparing = head + "…"
        self._preparing_kind = "edits"
        self._post(self._repaint_preparing)

        def progress(done, total, words=""):
            # PAD-489: the build's own bar and words, not a still "Preparing"
            words = str(words or "").strip().rstrip(".…")
            self._show_preparing(
                "%s: %s%s" % (head, words[:1].lower(), words[1:])
                if words else head + "…",
                int(done * 100 / total) if total else None)

        try:
            counts, _mode, _val, files = stern_engine.write_overrides(
                card, assets, out, scene_edits=scenes_on, progress=progress,
                **({"leave_out": left} if left else {}),
                log=lambda msg, level="info": self._log("[emulate] " + msg),
                cancel=lambda: (self._stopping or self._stopped
                                or self._cancel_prepare),
                run_card=picked)
        except FileNotFoundError as exc:
            self._log("[emulate] nothing to apply: %s" % exc)
            self._preparing = None
            return []
        except Exception as exc:                         # noqa: BLE001
            self._preparing = None
            self._overrides_refuse(
                "Your edits could not be prepared: %s" % exc)
            return None
        finally:
            self._preparing = None
            self._preparing_pct = None
            self._preparing_kind = None
            # the one button said "Cancel" for this; now it is "Starting…"
            self._post(self._paint_run_btn)
        if counts is None:
            self._overrides_refuse("the preparation was canceled")
            return None
        stern_engine.stamp_override_manifest(
            out, assets_fingerprint=rig.assets_fingerprint(assets))
        self._log("[emulate] %d card file(s) will be applied on top of the "
                  "card: %s" % (len(files),
                                ", ".join(p for p, _n in files[:6])))
        return self._live_ready(assets, out, self._with_override_modes(
            out, ["PAD_OVERRIDE_DIR=%s" % rig.wsl_path(out)]))

    # -- PAD-251: scene edits reaching the running game ("on the fly") -----
    def _live_ready(self, assets, out, env):
        self._live_ovr = ({"assets": os.path.normcase(os.path.abspath(assets)), "out": out}
                          if env is not None and self._scene_edits_on() else None)
        # PAD-305: the set the game runs, whatever the Scenes tick, for the
        # colour switch's live swap
        self._live_set = ({"assets": assets, "out": out} if env is not None
                          else None)
        if env is not None:            # PAD-2722: and which rows of the log are the user's own files
            self._elog_replaced(assets, self._leave_out())
        return env

    # -- PAD-305: the colour switch reaching the running game ("on the fly") --
    def _on_colour_stock(self):
        self._refresh_colour_note()
        self.colour_live()

    def colour_live(self):
        """The color switch (Stock colors, the Color profile tab's On/Off)
        flipped while a game runs.  On Spike 2 the profile is in the game
        program's drawing shaders (PAD-305 shader_profile), which the game
        compiled at boot, so the change can only take at the next Start: the
        status line under the tick says so.  False when no game runs on this
        project's edits."""
        o = self._live_set
        if (not o or not self._last_up or self._starting or self._stopping
                or not self._colour_src):
            return False
        try:
            if not self.emulate_overrides_var.get():
                return False
        except Exception:                                # noqa: BLE001
            return False
        self.set(colour_live="Takes effect when you Start the game again: "
                 "the colors are in the game program, which a running game "
                 "can't swap.")
        return True

    def _scene_edits_on(self):
        try:
            return bool(self.emulate_scene_edits_var.get())
        except Exception:                                # noqa: BLE001
            return True

    def live_scene_target(self, assets):
        """The override folder of the game running NOW over *assets*' edits, or None (no game
        up, or it runs the card as it is, or another project's edits)."""
        o = self._live_ovr
        if (not o or not self._last_up or self._starting or self._stopping
                or not assets):
            return None
        if os.path.normcase(os.path.abspath(assets)) != o["assets"]:
            return None
        return o["out"]

    def push_live_scene(self, card_path, data):
        """Write *data* over the running game's copy of scene *card_path*
        (``tools/spike2_emu/livescene.sh``).  ``"sent"``, ``"not_in_set"`` (the set the
        game started with does not hold it) or ``"failed"``.  Blocking: call it from a
        worker."""
        import tempfile
        folder = os.path.join(tempfile.gettempdir(), "spike2_live")
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "scene.radium")
            with open(path, "wb") as f:
                f.write(data)
            arg = rig.wsl_path(path) if sys.platform == "win32" else path
            r = self._run(self._cmd("livescene.sh", card_path, arg),
                          capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            self._log("[emulate] could not hand the running game the edited scene: %s" % exc)
            return "failed"
        said = ((r.stdout or b"") + (r.stderr or b"")).decode("utf8", "replace").strip()
        if r.returncode == 0:
            return "sent"
        if r.returncode == 3:
            return "not_in_set"
        self._log("[emulate] could not hand the running game the edited scene: %s"
                  % (said[-300:] or "exit %d" % r.returncode))
        return "failed"

    def _with_override_modes(self, out, env):
        from ...plugins.stern import engine as stern_engine
        try:
            modes = (stern_engine.read_override_manifest(out) or {}).get(
                "modes") or {}
        except Exception:                                # noqa: BLE001
            modes = {}
        stage = modes.get("dir") if isinstance(modes, dict) else None
        if not stage:
            return env
        names = ", ".join(modes.get("names") or ()) or "the project's modes"
        if not os.path.isdir(stage):
            self._overrides_refuse(
                "Your edits carry modes (%s), but their runtime folder %s is "
                "missing. Start again to rebuild the set." % (names, stage))
            return None
        stage_arg = rig.wsl_path(stage) if sys.platform == "win32" else stage
        cmd = (self._cmd_root("modes/tryit.sh", "install", stage_arg)
               if self.launch_as_root() else
               self._cmd("modes/tryit.sh", "install", stage_arg))
        try:
            r = self._run(cmd, capture_output=True, timeout=120)
            ok = r.returncode == 0
            said = ((r.stdout or b"") + (r.stderr or b"")).decode(
                "utf8", "replace").strip()
        except (OSError, subprocess.SubprocessError) as exc:
            ok, said = False, str(exc)
        if not ok:
            self._overrides_refuse(
                "Your edits carry modes (%s), and they could not be put in "
                "the emulator: %s" % (names, said[-400:]))
            return None
        self._log("[emulate] your edits carry modes (%s): their runtime runs "
                  "in this game, as on a card Written from the project"
                  % names)
        return list(env) + ["PAD_MODE_SO=%s" % rig.OVERRIDE_MODE_OBJECT]

    def _stage_fn(self):
        """PAD-121: ``App.stage_pending_replacements`` (the window's
        ``on_stage_pending`` callback), or None."""
        return self.window.cb.get("on_stage_pending")

    def _stage_pending(self, assets):
        from ...core.extract_feed import active_feed
        if active_feed(assets) is not None:
            self._log("[emulate] not started: the Extract is still running. "
                      "Start again when it has finished, and your "
                      "replacements will be in the game.")
            return False
        stage = self._stage_fn()
        self._preparing = "Applying your replacements…"
        self._post(self._repaint_preparing)
        # PAD-489: what the staging comes to is counted before it starts,
        # said (and asked about when it is long), then shown as it goes
        tracker = []

        def confirm(work):
            if not self._confirm_staging(work):
                return False
            if work:
                tracker.append(staging_work.Tracker(work))
                self._preparing_kind = "convert"
            return True

        def cancelled():
            return self._stopping or self._stopped or self._cancel_prepare

        def progress(kind, i, total, rel=""):
            # after a Cancel the staging only winds down: nothing it says
            # then is a conversion done
            if tracker and not cancelled():
                self._show_preparing(*tracker[0].step(kind, i, total, rel))

        try:
            # "Runs on the caller's worker thread" (App's docstring), as
            # the Tk panel called it
            # PAD-1197: a kind left out is not converted (only named when one is:
            # the stand-ins for the App's callback keep its older signature)
            left = self._leave_out()
            got = stage(assets, cancel_cb=cancelled, progress_cb=progress,
                        confirm_cb=confirm,
                        **({"leave_out": left} if left else {}))
        except Exception as exc:                         # noqa: BLE001
            self._overrides_refuse(
                "The replacements you assigned could not be applied to %s: %s"
                % (assets, exc))
            return False
        finally:
            if tracker:
                tracker[0].finish(cancelled=bool(cancelled()))
            self._preparing = None
            self._preparing_pct = None
            self._preparing_kind = None
            self._post(self._paint_run_btn)
        if got is None:
            self._log("[emulate] not started: nothing was converted, and "
                      "your project is as it was.")
            return False
        pending, staged, failures = got
        if cancelled():
            # PAD-489 (DragonRR: "cancel ... runs through files quickly for a
            # few seconds and then hangs"): a Cancel ends the Start HERE.  It
            # used to go on through every picture and into the override
            # build, which gave up only after its own scan of the project.
            if staged:
                notify = getattr(self.window, "folder_staged", None)
                if callable(notify):
                    self._post(notify, assets)
            done = tracker[0].converted if tracker else 0
            said = ("Canceled: the game was not started."
                    + (" The %d video%s converted before you canceled %s "
                       "kept, so the next Start goes on from there."
                       % (done, "" if done == 1 else "s",
                          "is" if done == 1 else "are") if done else ""))
            self._overrides_refuse(said, say=False)
            self._log_after_staging("[emulate] " + said)
            return False
        if pending and not staged:
            self._overrides_refuse(
                "None of the %d replacement(s) you assigned could be applied, "
                "so this run would be the stock card. %s"
                % (pending,
                   "; ".join("%s: %s" % (what, err)
                             for what, err in failures[:3])
                   or "See the log above."))
            return False
        if staged:
            self._log("[emulate] applied %d replacement(s) you assigned on "
                      "the Replace tabs to %s (the same thing a build does "
                      "before it repacks)" % (staged, assets))
            # the Replace tabs' previews still name the files just written
            # over; they now hold the picks, not the originals (PAD-209)
            notify = getattr(self.window, "folder_staged", None)
            if callable(notify):
                self._post(notify, assets)
        return True

    def _log_after_staging(self, text):
        """*text* in the log AFTER the staging's own lines, which travel
        through the app's message queue (a line posted straight to the log
        overtook them)."""
        queue = getattr(getattr(self.window, "app", None), "msg_queue", None)
        if queue is None:
            self._log(text)
            return
        from ...core.messages import LogMsg
        queue.put(LogMsg(text, "info"))

    def _confirm_staging(self, work):
        """PAD-489 (DragonRR: "no warning that there are a huge number of
        files to process and it will take a long time"): say what the
        staging is about to convert and about how long that takes, and when
        it converts clips for a minute or more, ask first.  True to go on."""
        if not work:
            return True
        secs = staging_work.estimate(work)
        what = work.says()
        self._log("[emulate] %s to convert before the game starts: %s on "
                  "this PC" % (what, staging_work.say_time(secs)))
        if not work.clips or secs < staging_work.ASK_FROM_S:
            return True
        n = len(work.clips)
        if len(work.coloured) == n:
            how = " with your color profile"
        elif work.coloured:
            how = (" (%d of the videos with your color profile)"
                   % len(work.coloured))
        else:
            how = ""
        one = n + work.pictures == 1
        ok = compat.messagebox.askyesno(
            "Before the game starts",
            "%s %s to be converted%s before this run can start. That "
            "takes %s on this PC.\n\n"
            "It is done once: later Starts reuse the converted videos until "
            "you change them or their color profile. While it runs, the "
            "Start button is a Cancel button, and the videos done by then "
            "are kept.\n\n"
            "Convert %s now?"
            % (what[:1].upper() + what[1:], "has" if one else "have", how,
               staging_work.say_time(secs), "it" if one else "them"))
        if not ok:
            self._log("[emulate] you chose not to convert them now.")
        return bool(ok)

    def _show_preparing(self, text, pct):
        """A long preparation's words and percentage on the State line and
        the footer's bar (PAD-489).  Painted at most four times a second,
        and always within a quarter of a second of the latest.  Once Cancel
        is pressed it says so until the work stops."""
        if self._cancel_prepare:
            text = CANCELLING
        self._preparing = text
        self._preparing_pct = pct
        if getattr(self, "_prep_paint_due", False):
            return
        self._prep_paint_due = True
        self._after(250, self._paint_preparing_due)

    def _paint_preparing_due(self):
        self._prep_paint_due = False
        self._repaint_preparing()

    def _overrides_refuse(self, message, say=True):
        """A refused Start: the reason stays beside the opt-in (orange)
        until the box or the folder changes, and goes to the log."""
        self._last_refusal = message            # PAD-1382: menu_shot says it on the Service menu tab
        if say:
            self._log("[emulate] " + message)
        self._post(lambda: self.set(ovr_hint=message, ovr_refused=True))

    def _no_rig(self):
        return no_rig()             # MenuShotMixin's way to ask (emulate_menushot.py)

    # -- the launch API the Modes tab uses (item 127) ----------------------
    def prepare_refuse(self, reason, say=True):
        self._overrides_refuse(reason, say=say)

    def set_preparing(self, text, pct=None):
        """The Modes tab's Try it progress, from its worker: the State word,
        its ⓘ and the footer, as the tab's own edits preparation shows."""
        if text is not None and self._cancel_prepare:
            text = CANCELLING
        if (text, pct) == (self._preparing, self._preparing_pct) and \
                self._preparing_kind == ("modes" if text is not None
                                         else None):
            return
        self._preparing = text
        self._preparing_pct = pct
        if text is not None:
            self._preparing_kind = "modes"
        elif self._preparing_kind == "modes":
            self._preparing_kind = None
        self._post(self._repaint_preparing)

    def _repaint_preparing(self):
        if self._stopping or self._stopped:
            return
        text = self._preparing
        self._paint_run_btn()
        if text is None:
            return
        if self._boot is not None:
            self._boot.before(boot_steps.EDITS, text, self._preparing_pct)
            self._boot_paint()
        self._set("state", text)
        self.set(state_tip=self._preparing_explain())
        self._footer("copy", self._preparing_pct, text)

    def _preparing_explain(self):
        if self._preparing_kind == "convert":
            return _CONVERT_EXPLAIN
        return rig._MODES_EXPLAIN if self._preparing_kind == "modes" \
            else rig._OVERRIDE_EXPLAIN

    def prepare_cancelled(self):
        return bool(self._cancel_prepare)

    def _launch_over(self, serial):
        self._post(self._tell_run_ended, serial)

    def _tell_run_ended(self, serial):
        cb = self.run_ended_cb
        if cb is None:
            modes = self.window.service("modes")
            cb = getattr(modes, "run_ended", None)
        if cb is None:
            return
        try:
            cb(serial)
        except Exception:                                # noqa: BLE001
            log.exception("run_ended")

    def launch_as_root(self):
        if no_rig():
            return False
        if sys.platform == "win32":
            # asked on the UI loop: a probe that just failed stands here
            # rather than blocking on wsl.exe again (PAD-1769)
            return bool(rig.wsl_home(retry=False))
        # a Linux desktop's Start is root where root needs no password
        # (PAD-871, rig.watch_cmd)
        return sys.platform != "darwin" and rig.linux_root_head() is not None

    def launch_state(self):
        return {
            "up": bool(self._last_up),
            "busy": bool(self._starting or self._stopping),
            # PAD-2227: why the last Start ended before the game came up
            "error": self._start_error,
            "overrides": self._overrides_wanted() is not None,
            "card": self._card(),
            "rig": rig.rig_available(),
        }

    def is_up(self):
        return bool(self._last_up)

    def launch_serial(self):
        return self._launch_serial

    def _refuse_start(self, reason):
        self.last_refusal = reason
        self.log("[emulate] " + reason)

    # ------------------------------------------------------------------
    # Start / Stop
    # ------------------------------------------------------------------
    @rpc
    def toggle(self):
        """The ONE Start/Stop button."""
        if self._preparing is not None and not self._stopping:
            if not self._cancel_prepare:
                self._cancel_prepare = True
                self.log("[emulate] canceling the preparation…")
                # PAD-489: said at once, and until the work has really
                # stopped (the clip being converted, then nothing more)
                self._preparing = CANCELLING
                self._repaint_preparing()
            return True
        if self._starting or self._stopping:
            return False
        if self._last_up or self._launched():
            self.stop()
        else:
            self.start()
        return True

    def _launched(self):
        """The watch.sh this tab launched is still running.  Until the status
        poll counts it (a wsl.exe start, a poll already in flight) the rig
        says nothing is up, and the one button must not offer a second
        launcher on that word (must survive #0)."""
        proc = self._proc
        if proc is None:
            return False
        try:
            return proc.poll() is None
        except Exception:                                # noqa: BLE001
            return True

    def _paint_run_btn(self):
        """``_run_label`` from what is known right now."""
        self._run_label(self._last_up or self._launched(),
                        self._starting or self._stopping)

    def _run_label(self, up, busy):
        if self._preparing is not None and not self._stopping:
            btn = ({"label": CANCELLING, "enabled": False, "mode": "busy"}
                   if self._cancel_prepare else
                   {"label": "Cancel", "enabled": True, "mode": "cancel"})
        elif busy or self._restart_wait or self._rebooting:
            btn = {"label": ("Restarting…" if self._restart_wait
                             or self._rebooting else
                             "Stopping…" if self._stopping else "Starting…"),
                   "enabled": False, "mode": "busy"}
        elif up:
            btn = {"label": "Stop emulator", "enabled": True, "mode": "stop"}
        else:
            btn = {"label": "Start emulator",
                   "enabled": bool(rig.rig_available()), "mode": "start"}
        self.set(run_btn=btn)

    def _note_the_runtime_is_a_different_machine(self):
        if runtime.known_state() != "ready" or \
                not runtime.distro_for("spike2"):
            return
        if self._runtime_noted:
            return
        self._runtime_noted = True
        self._log("[emulate] The emulator now runs in the Linux this app "
                  "installs (%s), which carries its whole toolchain. The "
                  "first run there builds the rig's binaries and copies the "
                  "card again; anything cached in this PC's own distro is "
                  "untouched, and PAD_RUNTIME=0 goes back to using it."
                  % runtime.DISTRO)

    def _clip_names_for_run(self, slot=None):
        """PAD-827: the playfield window's CLIPS list names each clip as the
        project's Video tab row does, from a map beside the volume file; what
        it sees comes back beside it and the status poll folds it into the
        project (plugins/stern/clip_seen.py)."""
        from ...core import rigslot
        from ...plugins.stern import clip_seen
        d = os.path.dirname(audio_ctl_file())
        n = self._elog_rig = rigslot.slot() if slot is None else slot
        project = self._assets()
        named = clip_seen.write_names(clip_seen.names_file(d, n), project)
        self._clip_merger = (clip_seen.Merger(clip_seen.seen_file(d, n), project)
                             if named else None)
        self._elog_new_run(project)       # PAD-1071: and the log lists this run's

    def _launch_env(self, src):
        # PAD_PACER: on a Mac the app's own binary paces the sound between
        # docker exec and ffplay (padbox.sh host_player, PAD-1109)
        # PAD_AUDIO=1: a rig is silent unless it is asked (PAD-253), and this
        # tab's run is the one that has a window and a Volume / Mute.
        # PAD_SOUNDLOG=1: the Sound and video log's sounds (PAD-1071, modes/soundlog.sh)
        env = ["PAD_AUDIO=1", "PAD_AUDIO_DUMP=30", "PAD_SOUNDLOG=1",
               "PAD_AUDIO_CTL=" + audio_ctl_file()] + \
            list(src) + self._machine_env() + self._edition_env() + \
            self._screen_env() + rig.mac_pacer_env()
        if self._launch_slot:
            env.append("PAD_SELECT=0")
            # PAD-2281: the slot replaces the game anyway; one load, not two
            env.append("PAD_WARM=0")
        elif self._select_touched:
            env.append("PAD_SELECT=1" if self._select_var.get()
                       else "PAD_SELECT=0")
        # last, so it wins: a session's app runs hidden and muted (PAD-309)
        from ...core import rigslot
        return env + rigslot.quiet_env()

    def _watch_cmd(self, env):
        if no_rig():
            return self._cmd("watch.sh", self.BACKSTOP_MIN, env=env)
        return rig.watch_cmd(self.BACKSTOP_MIN, env, savestates=True)

    def _kill_cmd(self):
        return self._cmd("killgame.sh") if no_rig() else rig.kill_cmd()

    def _reboot_cmd(self):
        return self._cmd("restartgame.sh") if no_rig() else rig.restart_cmd()

    def _load_cmd(self, slot):
        if no_rig():
            return self._cmd("loadgame.sh", slot, env=("PAD_RESTORE_KILL=1",))
        return rig.load_cmd(slot)

    def launch_card(self, path, select=False):
        """The Multi-boot tab's Run in emulator: this card, with the boot
        selector held on, launched exactly as Start would."""
        self.emulate_card_var.set(path or "")
        self._select_var.set(bool(select))
        self._select_touched = True
        self._select_hint()
        self.start()

    def launch_spike3_card(self, path):
        """PAD-1263, the Multi-boot tab's Run in emulator for a Spike 3
        multi-boot card: the tab already knows it is a Spike 3 card, so it is
        started on the Spike 3 rig at once rather than after the probe
        answers.  The rig runs the card's /games/game, which is its boot menu,
        so the menu comes up first as on the machine."""
        self.emulate_card_var.set(path or "")
        # marked after the card is set: the card's own probe, if it ran,
        # finds it probed already (and would only say the same)
        self._spike3_probed = self._card()
        self._spike3 = True
        self._spike3_why = ""
        self.start()

    #: PAD-2835: 1 while :meth:`launch_stock` starts a run: none of the project's edits go into it, whatever the tick says
    _stock_run = False

    def launch_stock(self, path, spike3):
        """PAD-2835: start the card *path* as it is, with none of the project's edits in the run (the tick for them stays
        as it was). ``""``, or why it did not start."""
        if self._last_up or self._starting or self._stopping or self._launched():
            return "the emulator is already running: stop it first"
        self.last_refusal = ""
        self._stock_run = True
        try:
            self.launch_spike3_card(path) if spike3 else self.launch_card(path)  # parity: dispatch, each era has its own rig
        finally:
            self._stock_run = False
        return str(self.last_refusal or "")

    def run_state(self):
        """PAD-2835: ``(up, busy, error)`` of this tab's run, for a caller off the page's thread."""
        return bool(self._last_up), bool(self._starting or self._stopping or self._launched()), self._start_error or ""

    def launch_with(self, prepare):
        """Item 127, Try it: Start with a caller's one-shot preparation.
        Returns whether the launch was accepted; ``last_refusal`` says why
        not."""
        self.last_refusal = ""
        if (self._last_up or self._starting or self._stopping
                or self._launched()):
            self._refuse_start("the emulator is already running: stop it "
                               "first, then try again.")
            return False
        if self._overrides_wanted() is not None:
            reason = ("Try it runs your modes as an override set, and "
                      "\"apply my edits\" is ticked, which is another one. A "
                      "run takes one set for now: untick it to try the modes.")
            self.last_refusal = reason
            self._overrides_refuse(reason)
            return False
        self._launch_prepare = prepare
        self._launch_accepted = False
        self.start()
        return bool(self._launch_accepted)

    # -- window seams (MainWindow._modes_play / _modes_try / Multi-boot) --
    def play(self):
        self.window.select_tab(self.ns)
        self.start()

    def try_it(self, prepare):
        """PAD-314 (Ales): the page stays on Modes, where the mode being tried is open and
        the Try it footer shows the run; its "Emulate tab" button goes there on purpose."""
        if not self.launch_with(prepare):
            return False, str(self.last_refusal or
                              "the Emulate tab did not start the run")
        return True, ""

    def run_card(self, path):
        self.window.select_tab(self.ns)
        self.launch_card(path, select=True)

    def start(self):
        prepare, self._launch_prepare = self._launch_prepare, None
        if self._starting or self._stopping:
            self._refuse_start("the emulator is already starting or stopping")
            return
        if self._menushot:
            # PAD-1382: the Service menu tab is reading a page on this rig
            # (a game only WAITING for the next page is ended below)
            self._refuse_start("the Service menu tab is reading the game's "
                               "real menu: Start when it is done")
            return
        # PAD-2166: an earlier Start's refusal ("the preparation was canceled")
        # is old news once this one begins; one of this Start's own shows again
        if getattr(self, "_last_refusal", ""):
            self._last_refusal = ""
            self._post(self._overrides_paint)
        try:            # PAD-1198: a Stop the last run's window left behind
            os.remove(stop_req_file())
        except OSError:
            pass
        if self._launched():
            # the watch.sh this tab started is still up: a second one would
            # be a second launcher (must survive #0)
            self._refuse_start("the emulator is already running: stop it "
                               "first, then try again.")
            return
        self._fill_card_now()
        if self._backup and self._backup_probed == self._card():
            self._refuse_start(self._backup)
            return
        # PAD-1644: Stern's game code download (.spk.zip) is not a card: say so
        # here, before a rig is claimed, rather than the rig's "no games partition"
        from ...plugins.stern.spike2_spk import not_a_card_words
        why = not_a_card_words(self._card())
        if why:
            self._refuse_start(why)
            return
        if not rig.rig_available():
            self._refuse_start("the emulator is not set up on this PC; use "
                               "Check setup on the Emulate tab")
            return
        # PAD-367: a Spike 3 card cannot be emulated - refuse it here, before
        # the rig is claimed and a 60 GB cache copy is made, with the reason
        # rather than the fuse2fs refusal the run would otherwise hit. Only a
        # card the pick-time probe has CONFIRMED is one; None (not yet asked,
        # or could not be asked) falls through and the run's own guard
        # (watch.sh) catches it without the copy.
        if self._spike3 is True:
            # PAD-1090: the Spike 3 rig, where this PC has it - the launcher
            # checks the rest (root, its build, qemu, CUSE) and says what is
            # missing; without it, PAD-367's refusal stands.
            if not rig.spike3_rig_present() or rig.spike3_check_cmd() is None:
                self._refuse_start(
                    "%s is a Stern Spike 3 card and cannot be emulated on "
                    "this PC (Spike 3 emulation is not set up here). Its "
                    "partitions are encrypted with a key kept in the "
                    "machine, not on the card%s." % (
                        os.path.basename(self._card()) or "this card",
                        " (%s)" % self._spike3_why if self._spike3_why else ""))
                return
            self._start_spike3(prepare)
            # PAD-1272: a Try it (launch_with) on a Spike 3 card runs its prepare there
            self._launch_accepted = prepare is not None
            return
        # A TICKET'S RIG IS TAKEN NOW, for this run, and given back at Stop
        # (core/rigslot.py claim_for_run). Nothing changes without a ticket.
        from ...core import rigslot
        if rigslot.claim_for_run() is None:
            busy = ", ".join("rig %d: %s" % (r["slot"], r["holder"])
                             for r in rigslot.board()[1:] if r["holder"])
            self._refuse_start("every emulator rig is in use right now (%s). "
                               "Try again when one is free." % busy)
            return
        self._cancel_prepare = False
        self._starting = True
        self.set(screen_live="")
        self._run_label(False, True)
        self._set("state", "Starting…")
        self._boot_begin(Spike2Boot)
        self._up_seen = self._stop_asked = False
        if self._start_error:
            if self.get("hint") == self._start_error:
                self._hint("")
            self._start_error = ""
        src = self._source_env()
        if src is None:
            self._starting = False
            self._run_label(False, False)
            self._set("state", "Not running")
            self._boot_clear()
            self._refuse_start(self.get("hint") or "")
            return
        env = self._launch_env(src)
        self._clip_names_for_run()
        # PAD-173: a lock this game will not give is worth saying once more
        # here, because the log is what a user sends when it "did not work".
        if self._mains_note:
            self._log("[emulate] " + self._mains_note)
        ovr_request = self._overrides_wanted()
        self._live_ovr = None
        self._run_ovr = None
        self._live_set = None               # PAD-2289: a run without edits has no set of the last one
        self._see_started()
        ovr_selector = bool(self._select_var.get())
        prepare_card = self._card()
        self._select_probe_kick()
        self._launch_serial += 1
        serial = self._launch_serial

        def over():
            if not self._last_up:
                self._launch_over(serial)

        def down():
            self._boot_clear()          # why it did not start is said already
            self._set("state", "Not running")
            self._run_label(False, False)
            # a Start that ended before anything ran leaves no preparation
            # words on the ⓘ or the footer ("Cancelling…", PAD-489) for the
            # next status poll to clear
            self.set(state_tip="")
            self._paint_footer()

        def run():
            self._menu_end()        # PAD-2596: the rig is this Start's now
            if not no_rig():
                self._note_the_runtime_is_a_different_machine()
                self._reattach_data_disk()
            if sys.platform == "darwin" and not no_rig():
                state = self._docker_probe()
                if state != "ok":
                    self._log("[emulate] Docker is %s. The emulator runs in a "
                              "container on macOS, so it cannot start without "
                              "it." % {
                                  "absent": "not installed",
                                  "engineless": "installed, but nothing on "
                                                "this Mac can run a container",
                              }.get(state, "not running"))
                    self._starting = False
                    self._post(lambda: (self._docker_apply(state), down()))
                    if prepare is not None:
                        over()
                    return
            if not no_rig() and not self._rig_layer_up():
                self._starting = False
                self._post(down)
                if prepare is not None:
                    over()
                return
            if ovr_request is not None:
                extra = self._prepare_overrides(*ovr_request,
                                                selector=ovr_selector)
                if extra is None:
                    self._starting = False
                    self._post(down)
                    if prepare is not None:
                        over()
                    return
                env.extend(extra)
            if prepare is None:
                self._run_ovr = (prepare_card, ovr_selector,
                                 list(extra) if ovr_request is not None else [])
            if prepare is not None:
                self._preparing = "Preparing your modes…"
                self._preparing_kind = "modes"
                self._post(self._repaint_preparing)
                try:
                    more = prepare(prepare_card)
                except Exception as exc:                 # noqa: BLE001
                    self._log("[emulate] the run could not be prepared: %s"
                              % exc)
                    more = None
                finally:
                    self._preparing = None
                    self._preparing_pct = None
                    self._preparing_kind = None
                    self._post(self._paint_run_btn)
                if more is None:
                    reason = getattr(prepare, "last_reason", "")
                    self.prepare_refuse(
                        reason or "the run was not prepared (the Modes tab "
                                  "says why)",
                        say=not reason)
                    self._starting = False
                    self._post(down)
                    return
                if self._cancel_prepare:
                    self.prepare_refuse("the preparation was canceled; "
                                        "nothing was started")
                    self._starting = False
                    self._post(down)
                    over()
                    return
                env.extend(more)
            env.extend(self._elog_stage_env(env, prepare_card))
            self.last_refusal = ""
            timesync.quiet_clocks_async(self._log)   # PAD-1307: the clock
            cmd = self._run_argv = list(self._watch_cmd(env))
            self._log("[emulate] %s" % " ".join(str(c) for c in cmd))
            try:
                self._proc = self._popen(cmd, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] failed to start: %s" % exc)
                self._proc = None
                self._starting = False
                self._post(down)
                over()
                return
            self._starting = False
            self._started_here = True
            self._post(self._boot_ahead)
            # Launched: the button keeps the disabled "Starting…" (as Tk's
            # did) until the rig's own answer turns it into "Stop emulator",
            # and that answer is asked for now rather than at the idle
            # cadence (10 s) - an enabled Start there was a second launcher.
            self._post(lambda: (self._run_label(False, True),
                                self._poll_soon()))
            box = {}
            guest = []          # PAD-2227: what a start that died says
            try:
                for raw in self._proc.stdout:
                    line = raw.decode("utf-8", "replace").rstrip()
                    self._log("[emulate] " + line)
                    if line.startswith("[guest]"):
                        guest.append(line[len("[guest]"):])
                    elif line.startswith("[watch]"):
                        self._post(self._boot_line, serial, line)
                    prog = rig.card_copy_progress(line)
                    building = rig.box_build_line(line, box)
                    if building is not None and prog is None:
                        # PAD-769: the Mac's first Start builds a container,
                        # and the label says so instead of "Not running"
                        self._copying = None if self._stopping \
                            else (building or None)
                        self._copying_pct = None
                        self._copying_tip = rig.box_explain(box)
                        if self._copying:
                            self._post(self._push_copy, self._copying, None)
                    elif prog is not None and not self._stopping:
                        self._copying = prog
                        self._copying_tip = rig._COPY_EXPLAIN
                        m = rig._CARD_COPY_RE.match(line)
                        self._copying_pct = int(m.group(4)) if m else None
                        self._post(self._push_copy, prog, self._copying_pct)
                    elif self._copying is not None and \
                            line.startswith("[card]"):
                        self._copying = None
                        self._post(self._boot_ahead)
                    fields = rig.playfield_launch(line)
                    if fields:
                        self._open_playfield(fields)
            except Exception:                            # noqa: BLE001
                pass
            finally:
                proc, rc = self._proc, None
                try:
                    rc = proc.wait(timeout=10) if proc is not None else None
                except Exception:                        # noqa: BLE001
                    rc = None
                self._proc = None
                self._copying = None
                self._post(self._boot_run_over, serial, rc)
                # PAD-2227: watch.sh gave up before the game came up (the guest
                # could not start a program, a refusal of its own). Say why on
                # the tab instead of going quietly back to "Not running".
                if rc and not self._up_seen and not self._last_up and \
                        not (self._stopping or self._stop_asked or self._stopped):
                    why = start_failure_text(guest, rc)
                    self._start_error = why
                    self._refuse_start(why)
                    self._post(lambda: self._hint(why))
                # a launch that ended before the rig ever said "up" started
                # nothing: a later run on this rig is somebody else's, and
                # quitting must leave it alone (shutdown_sync)
                if not self._last_up:
                    self._started_here = False
                self._post(self._paint_run_btn)
                over()

        def guarded():
            try:
                run()
            except Exception as exc:                     # noqa: BLE001
                log.exception("emulate start")
                self._log("[emulate] failed to start: %s" % exc)
                self._proc = None
                self._preparing = None
                self._starting = False
                self._post(down)
                over()

        self._launch_accepted = prepare is not None
        self._thread(guarded)

    def _s3_prepare(self, prepare, card):
        """PAD-1272: Try it's preparation for a Spike 3 run (the Spike 2 start's
        protocol): its env lines, or None when it refused or was canceled
        (said, as there)."""
        self._preparing = "Preparing your modes…"
        self._preparing_kind = "modes"
        self._post(self._repaint_preparing)
        try:
            more = prepare(card)
        except Exception as exc:                     # noqa: BLE001
            self._log("[emulate] the run could not be prepared: %s" % exc)
            more = None
        finally:
            self._preparing = None
            self._preparing_pct = None
            self._preparing_kind = None
            self._post(self._paint_run_btn)
        if more is None:
            reason = getattr(prepare, "last_reason", "")
            self.prepare_refuse(reason or "the run was not prepared (the Modes tab "
                                          "says why)", say=not reason)
            return None
        if self._cancel_prepare:
            self.prepare_refuse("the preparation was canceled; nothing was started")
            return None
        return list(more)

    # -- PAD-2115: a Spike 3 run with the project's edits, no card built ------
    @staticmethod
    def _s3_title_index(path):
        """``("<title>-<version>.sidx",)`` of a Spike 3 card (what ``override_base_card``
        compares two cards by), or ``()`` when it can't be read."""
        try:
            from ...plugins.stern import spike3_card
            title, version = spike3_card.card_title(path)
        except Exception:                                # noqa: BLE001 - no key, unreadable
            return ()
        if not title or not version:
            return ()
        return ("%s-%s.sidx" % (title, version.replace(".", "_")),)

    @staticmethod
    def _s3_card_rec(path):
        st = os.stat(path)
        return {"path": os.path.abspath(path), "size": st.st_size, "mtime": int(st.st_mtime)}

    def _s3_prepare_overrides(self, picked, assets):
        """PAD-2149: :meth:`_s3_prepare_overrides_inner` with "Stock colors: leave out my color
        profile" held, as :meth:`_prepare_overrides` holds it on Spike 2: the set's game program
        then keeps its stock shaders, and the set's record says so (a flip rebuilds it)."""
        from ...core import colour_profile
        stock = False
        try:
            stock = bool(self.emulate_colour_stock_var.get())
        except Exception:                                # noqa: BLE001
            pass
        if stock and colour_profile.for_project(assets) is not None:
            self._log("[emulate] stock colors: your color profile is left out of this run")
        with colour_profile.forced(False if stock else None):
            return self._s3_prepare_overrides_inner(picked, assets)

    def _s3_prepare_overrides_inner(self, picked, assets):
        """The Spike 3 override set for a Start with "apply my edits" ticked
        (plugins/stern/spike3_write.write_overrides): ``(mode_so, files)`` for the
        launcher's ``--mode-so`` / ``--mode-files`` (``(None, None)``: nothing to apply,
        a plain run), or None when it was refused or canceled (said, as on Spike 2).
        A set still current for this card, project and edits is reused where it is."""
        import json
        from ...core.checksums import read_checksums
        from ...plugins.stern import engine as stern_engine, spike3_write
        if not os.path.isdir(assets):
            self._overrides_refuse("There is no assets folder to apply: %s" % (assets or "(none)"))
            return None
        if not read_checksums(assets):
            self._overrides_refuse(
                "%s has no .checksums.md5 baseline, so nothing there can be told apart from the "
                "card's own assets. Re-extract the card and the edits you make in the new folder "
                "can be run here." % assets)
            return None
        if self._stage_fn() is not None and not self._stage_pending(assets):
            return None
        base, note = rig.override_base_card(picked, assets, self._s3_title_index)
        if note:
            self._log("[emulate] " + note)
        out = rig.spike3_overrides_dir()
        mpath = os.path.join(out, spike3_write.SET_MANIFEST)
        try:
            with open(mpath, encoding="utf-8") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            manifest = None
        why = rig.overrides_reason(manifest, base, assets, rig.assets_fingerprint(assets),
                                   run_card=picked)
        if not why:
            why = rig.preview_modes_reason(manifest, assets)
        if not why:
            res = manifest.get("result") or {}
            self._log("[emulate] your edits are unchanged since the set in %s was prepared: "
                      "reusing it" % out)
            return res.get("mode_so"), res.get("files")
        self._log("[emulate] preparing your edits (%s)" % why)
        head = "Preparing your edits"
        self._preparing = head + "…"
        self._preparing_kind = "edits"
        self._post(self._repaint_preparing)

        def progress(done, total, words=""):
            words = str(words or "").strip().rstrip(".…")
            self._show_preparing("%s: %s%s" % (head, words[:1].lower(), words[1:])
                                 if words else head + "…",
                                 int(done * 100 / total) if total else None)

        try:
            # another card than the one the edits were measured on (one PAD built, whose
            # files may have grown): each changed file goes on whole, not as byte ranges
            other = (os.path.normcase(os.path.abspath(base))
                     != os.path.normcase(os.path.abspath(picked)))
            res = spike3_write.write_overrides(
                base, assets, out, progress=progress, whole_files=other,
                log=lambda msg, level="info": self._log("[emulate] " + msg),
                cancel=lambda: self._stopping or self._stopped or self._cancel_prepare)
        except stern_engine.NothingToWrite:
            self._log("[emulate] nothing to apply: no edit in your assets folder differs from "
                      "the card, so it runs as it is")
            return None, None
        except Exception as exc:                         # noqa: BLE001
            self._overrides_refuse("Your edits could not be prepared: %s" % exc)
            return None
        finally:
            self._preparing = None
            self._preparing_pct = None
            self._preparing_kind = None
            self._post(self._paint_run_btn)
        if res is None:
            self._overrides_refuse("the preparation was canceled; nothing was started")
            return None
        from ...core import colour_profile
        from ...plugins.stern import mode_write
        from ...plugins.stern.image_compact import IMAGE_REV
        rec = {"spike3": True, "card": self._s3_card_rec(base), "run_card": self._s3_card_rec(picked),
               "assets": os.path.abspath(assets),
               "assets_fingerprint": rig.assets_fingerprint(assets),
               "colour_profile": colour_profile.signature(assets), "image_rev": IMAGE_REV,
               "result": res}
        try:
            if mode_write.held_modes(assets):
                rec["modes_preview"] = bool(mode_write.preview_on())
        except Exception:                                # noqa: BLE001
            pass
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
        files = res["whole"] + [p for p in res["ranges"] if p not in res["whole"]]
        self._log("[emulate] %d card file(s) will be applied on top of the card: %s%s"
                  % (len(files), ", ".join(files[:6]), ", ..." if len(files) > 6 else ""))
        if res.get("modes"):
            self._log("[emulate] with your modes: %s" % ", ".join(res["modes"]))
        return res.get("mode_so"), res.get("files")

    # -- PAD-1090: a Spike 3 card, on the Spike 3 rig ----------------------
    #: How long a Spike 3 run may last before the rig ends it itself, like
    #: the Spike 2 run's BACKSTOP_MIN.
    S3_MINUTES = 240

    def _start_spike3(self, prepare=None):
        """Check the Spike 3 rig, take a rig slot, and run the card in its
        window (s3launch.sh: the card into the store the first time, then
        s3run.sh --window). The run's lines go to the log; the button is
        Stop while it runs; Stop asks s3launch.sh --stop.

        PAD-1272: *prepare* (Try it, :meth:`launch_with`) is called with the
        card once the rig is checked; its ``PAD_S3_MODE_SO`` /
        ``PAD_S3_MODE_FILES`` lines become the launcher's ``--mode-so`` /
        ``--mode-files``. None from it refuses the run, as on Spike 2."""
        from ...core import rigslot
        slot = rigslot.claim_for_run()
        if slot is None:
            busy = ", ".join("rig %d: %s" % (r["slot"], r["holder"])
                             for r in rigslot.board()[1:] if r["holder"])
            self._refuse_start("every emulator rig is in use right now (%s). "
                               "Try again when one is free." % busy)
            return
        slot = slot or 1                    # 0 = no ticket: the first slot
        card = self._card()
        # PAD-2115: "apply my edits" - the project's edits as an override set, no card built
        ovr = self._overrides_wanted() if prepare is None else None
        stock = self._stock_run             # PAD-2835: nobody is there to press Guided Setup away
        # sound on, and the panel's volume / Mute follow it LIVE through
        # audio_ctl.json, as on Spike 2 - deciding Mute once at Start meant a
        # box unticked after Start never sounded (David). Off only for the
        # runs that are always silent (a session's, a hidden one: PAD-309)
        from ...core import rigslot as _rs
        audio = not _rs.muted()
        try:            # PAD-1198: a Stop an earlier window left on this rig
            os.remove(stop_req_file(slot))
        except OSError:
            pass
        self._see_started()
        self._starting = True
        self._cancel_prepare = False
        self._s3_slot = slot
        self._clip_names_for_run(slot)      # PAD-2754: the Sound and video log, as a Spike 2 run's
        self._s3_label = "Starting Spike 3…"
        self._s3_foot = ("boot", 40, "Starting the Spike 3 emulator")
        self._run_label(False, True)
        self._set("state", self._s3_label)
        self._boot_begin(Spike3Boot)
        boot = self._boot

        def run():
            try:
                self._menu_end()    # PAD-2627: the rig is this Start's now
                # the shared card store holds the cards already decrypted
                # (s3store.py default_store): a WSL restart detaches it
                if sys.platform == "win32":
                    self._reattach_card_store(runtime.wsl_distro())
                out = self._run(rig.spike3_check_cmd(), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
                text = out.stdout.decode("utf-8", "replace")
                ok, what = rig.parse_s3check(text)
                if ok is False and "s3setup:" in text and what.startswith("packages:"):
                    # only packages missing: install them, once, and look again
                    self._log("[emulate] setting up Spike 3 emulation on this "
                              "PC (once, a few minutes): %s" % what)
                    self._post(self._set, "state", "Setting up Spike 3 emulation…")
                    self._post(lambda: (boot.before(boot_steps.SETUP), self._boot_paint())
                               if self._boot is boot else None)
                    sp = self._popen(rig.spike3_setup_cmd(), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)
                    for raw in sp.stdout:
                        line = raw.decode("utf-8", "replace").rstrip()
                        if line:
                            self._log("[emulate] " + line)
                    sp.wait()
                    out = self._run(rig.spike3_check_cmd(), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=60)
                    ok, what = rig.parse_s3check(out.stdout.decode("utf-8", "replace"))
                if ok is not True:
                    self._starting = False
                    self._s3_slot = self._s3_label = None
                    rigslot.release_claimed()
                    msg = ("Spike 3 emulation is not set up on this PC: %s." % what
                           if what else "Spike 3 emulation could not be checked on this PC.")
                    self._post(lambda: (self._refuse_start(msg),
                                        self._s3_boot_over(boot, msg),
                                        self._set("state", "Not running"),
                                        self._paint_run_btn()))
                    return
                keyfile = rig.spike3_keyfile(card, project=self._assets() or None)
                if keyfile:
                    self._log("[emulate] Spike 3 key: %s" % keyfile)
                mode_so = mode_files = None
                if ovr is not None:
                    got = self._s3_prepare_overrides(card, ovr[1])
                    if got is None:
                        self._starting = False
                        self._s3_slot = self._s3_label = None
                        rigslot.release_claimed()
                        self._post(lambda: (self._boot_clear(),     # the reason is said already
                                            self._set("state", "Not running"),
                                            self._paint_run_btn()))
                        return
                    mode_so, mode_files = got
                walk = stock
                if prepare is not None:
                    more = self._s3_prepare(prepare, card)
                    if more is None:
                        self._starting = False
                        self._s3_slot = self._s3_label = None
                        rigslot.release_claimed()
                        self._post(lambda: (self._boot_clear(),     # the reason is said already
                                            self._set("state", "Not running"),
                                            self._paint_run_btn()))
                        return
                    kv = dict(e.split("=", 1) for e in more if "=" in e)
                    mode_so, mode_files = kv.get("PAD_S3_MODE_SO"), kv.get("PAD_S3_MODE_FILES")
                    walk = kv.get("PAD_S3_AUTOGUIDE") == "walk"
                if ovr is not None and (mode_so or mode_files):     # PAD-2722: which rows are the user's files
                    self._elog_replaced(ovr[1], self._leave_out())
                restore, self._s3_restore = self._s3_restore, None
                # PAD-2149: "Show it through the machine's screen" - the same renderer
                # filter as a Spike 2 run's (PAD-408), handed through the launcher
                screen = dict(e.split("=", 1) for e in self._screen_env()).get("PAD_SCREEN_GLSL")
                cmd = rig.spike3_launch_cmd(card, slot, self.S3_MINUTES, audio=audio,
                                            keyfile=keyfile,
                                            audio_ctl=audio_ctl_file() if audio else None,
                                            restore=None if (mode_so or mode_files) else restore,
                                            mode_so=mode_so, mode_files=mode_files,
                                            screen_glsl=screen, walk_setup=walk,
                                            soundlog=self._elog_stage3(card),
                                            rewind=self.emulate_rewind_var.get())
                self._run_argv = cmd = list(cmd)
                self._log("[emulate] %s" % " ".join(str(c) for c in cmd))
                self._proc = self._popen(cmd, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT)
                self._starting = False
                self._started_here = True
                self._post(self._paint_run_btn)
                decade = [-1]               # the last tenth of the decrypt logged
                for raw in self._proc.stdout:
                    line = raw.decode("utf-8", "replace").rstrip()
                    foot = self._s3_footer_for(line)
                    if s3_progress_logged(line, decade):
                        m = S3_STORE_PROGRESS.match(line)
                        self._log("[emulate] " + ("%s (%s%%)" % (foot[2], m.group(1))
                                                  if m else line))
                    fields = rig.playfield_launch(line)
                    if fields:                  # the virtual playfield (s3pf.py)
                        self._post(self._open_playfield, fields)
                    if (line.startswith("[s3run] exec ") and _on_mac()
                            and not self._vnc_opened):
                        # PAD-2186: the game is on the Spike 3 box's display,
                        # shown through Screen Sharing as a Spike 2 run's is
                        self._vnc_opened = True
                        try:
                            self._popen(["open", STERN_BOX_VNC_URL])
                            self._log("[emulate] opening the picture in Screen "
                                      "Sharing (VNC password: pinball)")
                        except Exception:                    # noqa: BLE001
                            pass
                    self._post(self._s3_boot_line, boot, line, foot)
                    if foot:
                        self._s3_foot = foot
                        self._post(self._paint_footer)
                        if foot[0] == "run":
                            self._post(self._look_for_window)
                        self._s3_label = (foot[2] if foot[0] != "run"
                                          else "Running (Spike 3, rig %s)" % slot)
                        self._post(self._set, "state", self._s3_label)
                        continue
                    label = self._s3_progress(line, slot)
                    if label:
                        self._s3_label = label
                        self._post(self._set, "state", label)
            except Exception as exc:                     # noqa: BLE001
                log.exception("spike3 start")
                self._log("[emulate] failed to start: %s" % exc)
                boot.why = boot.why or "The game did not start: %s" % exc
            finally:
                self._proc = None
                self._starting = False
                self._s3_label = None
                self._s3_foot = None
                self._vnc_opened = False
                if not self._stopping:
                    self._s3_slot = None
                    rigslot.release_claimed()
                    self._post(lambda: (self._s3_boot_over(boot),
                                        self._set("state", "Not running"),
                                        self._paint_run_btn()))

        self._thread(run)

    def _s3_boot_line(self, boot, line, foot):
        """A line of the Spike 3 run *boot* is about, to its steps."""
        if boot is not self._boot or not boot.under_way:
            return
        copied = foot is not None and foot[0] == "copy"
        if boot.line(line, *((foot[2], foot[1]) if copied else ())):
            self._boot_paint()
        self._boot_state()

    def _s3_boot_over(self, boot, why=""):
        """That run has ended: before Ready it failed, and the card says why."""
        if boot is not self._boot:
            return
        if boot.under_way:
            self._boot_fail(why or boot.why or "The game did not start. The log says why.")
        elif not boot.failed:
            self._boot_clear()

    @staticmethod
    def _s3_progress(line, slot):
        """The state label a launcher line moves the tab to, or None."""
        if line.startswith("s3launch: failed - "):
            return "Not running - " + line[len("s3launch: failed - "):]
        if line.startswith("s3launch: decrypting"):
            return "Preparing the Spike 3 card (first time only)…"
        if line.startswith(("[s3run] exec ", "[s3run] the game is back from the save state")):
            return "Running (Spike 3, rig %s)" % slot
        return None

    @staticmethod
    def _s3_footer_for(line):
        """(kind, pct, text) for the footer's steps (Copy card, Boot, Node
        boards, Ready) from a Spike 3 run line, or None - the Spike 3 twin of
        status.sh's boot_pct. s3prog.py says the boot's progress; the
        launcher says the once-only steps before it."""
        m = re.match(r"\[s3run\] progress (\w+) (\d+) (.*)$", line)
        if m:
            return m.group(1), int(m.group(2)), m.group(3)
        if line.startswith("s3launch: decrypting"):
            return "copy", 5, "Preparing the Spike 3 card (first time only)…"
        m = S3_STORE_PROGRESS.match(line)
        if m:       # PAD-1238: the bytes read of the whole card, every 2 s
            pct, done, total, eta = (int(m.group(1)), int(m.group(2)),
                                     int(m.group(3)), m.group(4))
            text = "Preparing the Spike 3 card (first time only): %.1f of %.1f GB" % (
                done / 1000.0, total / 1000.0)
            if eta != "-" and pct < 100:
                text += ", " + _eta_text(int(eta))
            return "copy", 5 + pct * 90 // 100, text
        if line.startswith("s3launch: building the Spike 3 rig"):
            return "copy", 50, "Building the Spike 3 emulator (first time only)…"
        if line.startswith("s3launch: starting slot"):
            return "boot", 40, "Starting the Spike 3 emulator"
        return None

    def _muted_for_spike3(self):
        """The panel's Mute: Spike 3 sound plays only when it is off."""
        try:
            return bool(self._mute_var.get())
        except Exception:                                # noqa: BLE001
            return True                     # unknown: rig runs stay muted

    def _open_playfield(self, fields):
        if sys.platform != "win32":
            return
        # a hidden run (a session's app, PAD-309) puts no window on the
        # desktop: a rig older than PAD-2254 still asks for the playfield
        from ...core import rigslot as _rs
        if _rs.hidden():
            return
        if self._pf_proc is not None and self._pf_proc.poll() is None:
            return
        py = rig.windows_python()
        if not py:
            self._log("[emulate] the run asked PAD to open the playfield "
                      "window, and there is no Python here to open it with. "
                      "The game itself is unaffected.")
            return
        script = os.path.join(rig.rig_dir(), "playfield.py")
        cmd = [py, script, fields["game"]]
        if fields.get("savestates") == "1":
            cmd.append("--savestates")
        env = dict(os.environ)
        # logdir: a Spike 3 run's slot directory, where its padvid.log feeds
        # the window's CLIPS list (PAD-1183); a Spike 2 run's window finds
        # its logs from PAD_ROOT itself
        for key, name in (("root", "PAD_ROOT"), ("tables", "PAD_TABLES"),
                          ("root_wsl", "PAD_ROOT_WSL"), ("logdir", "PAD_LOGDIR")):
            if fields.get(key):
                env[name] = fields[key]
        # WHICH RIG (core/rigslot.py): the window titles itself with it, and a
        # rig >= 1's window carries the marker its own Stop matches on (and
        # every other rig's Stop leaves alone) - watch.sh's launch does both.
        from ...core import rigslot
        n = int(fields.get("slot") or rigslot.slot() or 0)
        if n:
            env["PAD_SLOT"] = str(n)
            cmd.append("--pad-slot=%d" % n)
        if rigslot.label():
            env["PAD_LABEL"] = rigslot.label()
        # its switch helpers call back into the distro the rig runs in
        if not env.get("PAD_WSL_DISTRO"):
            from ...core import runtime as _rt
            try:
                d = _rt.wsl_distro()
            except Exception:                            # noqa: BLE001
                d = None
            if d:
                env["PAD_WSL_DISTRO"] = d
        # PAD-204: the window's status bar moves this tab's volume / Mute
        env["PAD_AUDIO_CTL"] = audio_ctl_file()
        try:
            # its own output to a file: a window that dies at once left no
            # trace at all (PAD-1090: "I'm not seeing the playfield window")
            pflog = os.path.join(tempfile.gettempdir(),
                                 "pad_playfield_rig%d.log" % (n or 0))
            try:
                out = open(pflog, "w", encoding="utf-8", errors="replace")
            except OSError:
                out = None
            if out is not None:
                self._pf_proc = self._popen(cmd, env=env, stdout=out,
                                            stderr=subprocess.STDOUT)
                self._log("[emulate] the playfield window's own log: %s" % pflog)
            else:
                self._pf_proc = self._popen(cmd, env=env)
            self._log("[emulate] opened the virtual playfield window here — "
                      "this WSL cannot start Windows programs itself.")
        except Exception as exc:                         # noqa: BLE001
            self._pf_proc = None
            self._log("[emulate] could not open the playfield window: %s"
                      % exc)

    def _close_playfield(self, grace=8):
        proc, self._pf_proc = self._pf_proc, None
        if proc is None:
            return
        try:
            proc.wait(timeout=grace)
        except Exception:                                # noqa: BLE001
            try:
                proc.kill()
                self._log("[emulate] the playfield window did not close "
                          "itself; closed it here.")
            except Exception:                            # noqa: BLE001
                pass

    def stop(self):
        if self._stopping:
            return
        self._stopping = True
        self._stop_asked = True         # PAD-2227: a killed start is no failure
        self._launch_slot = None
        self._copying = None
        self._copying_pct = None
        self._run_label(True, True)
        self._boot_clear()
        self._set("state", "Stopping…")

        def run():
            needs_restart = False
            s3 = self._s3_slot
            if s3 is None and self._spike3_era() and rig.spike3_rig_present():  # parity: dispatch, each era has its own rig
                # a Spike 3 card after an app restart: this app no longer
                # knows the run's slot, and the Spike 2 stop (killgame.sh on
                # slot 0) cannot end it (David: "it looks like it's already
                # running but it's not"). The Spike 3 stop of this app's rig
                # slot, which also ends anything a run left behind there.
                from ...core import rigslot as _rs
                s3 = _rs.slot()
                if not s3:  # parity: dispatch, each era has its own rig
                    try:            # the slot the lock board says is ours
                        mine = [r["slot"] for r in _rs.board()[1:]
                                if r.get("holder") and r["holder"] == _rs.label()]
                    except Exception:                    # noqa: BLE001
                        mine = []
                    s3 = mine[0] if mine else 1
            try:
                kill = (rig.spike3_stop_cmd(s3) if s3 is not None  # parity: dispatch, each era has its own stop command
                        else self._kill_cmd())
                out = self._run(kill, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
                for line in out.stdout.decode("utf-8",
                                              "replace").splitlines():
                    self._log("[emulate] " + line)
                    if rig._NEEDS_WSL_RESTART in line:
                        needs_restart = True
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] stop failed: %s" % exc)
            proc = self._proc
            if proc is not None:
                try:
                    proc.wait(timeout=20)
                except Exception:                        # noqa: BLE001
                    try:
                        proc.kill()
                    except Exception:                    # noqa: BLE001
                        pass
            self._close_playfield()
            # the rig goes back the moment it is not used (claim_for_run)
            from ...core import rigslot
            rigslot.release_claimed()
            self._s3_slot = self._s3_label = None
            self._stopping = False
            if self._restart_wait:
                self._post(self._restart_when_down)
            if needs_restart and sys.platform == "win32":
                self._post(self._offer_wsl_restart)
            # the next poll re-reads the status (Stop is VERIFIED)
            self._post(self._poll_soon)
            # nothing uses the old card cache now: its move can finish
            # (PAD-1459), in a thread of its own, after Stop's own work
            self._cache_move_later()

        self._thread(run)

    # -- PAD-305: the Color profile tab's "Try it in the emulator" ----------
    def try_colour(self):
        """Run this project's edits with its color profile: the opt-in on,
        Stock colors off, and the game started, or stopped and started again
        when one is running (the profile is in the game program's shaders,
        which the game compiles at boot, so only a fresh Start shows it).
        Returns the sentence the Color profile tab shows."""
        if not self._card():
            return ("Pick a card image on the Emulate tab first (the one you "
                    "extracted, or any card of this game).")
        if self._starting or self._stopping or self._preparing is not None:
            return "The emulator is busy starting or stopping; try again in a moment."
        self.emulate_overrides_var.set(True)
        self.emulate_colour_stock_var.set(False)
        self.set(colour_live="")
        if self._last_up or self._launched():
            self._restart_wait = 40
            self.stop()
            return "Restarting the game with your color profile..."
        self.start()
        return "Starting the game with your color profile..."

    # -- PAD-735: Restart game ----------------------------------------------
    @rpc
    def restart(self):
        """The Restart game button (here, and the playfield window's): the
        game booted again, as switching the machine off and on does - and
        ONLY the game (PAD-738). The run that is up does it itself
        (restartgame.sh asks watch.sh), so the game window goes back to the
        boot screen and the virtual playfield stays open. A run that does not
        take the request in time is restarted the old way, Stop and then
        Start."""
        if self._starting or self._stopping or self._preparing is not None \
                or self._restart_wait or self._rebooting:
            return False
        if not (self._last_up or self._launched()):
            return False
        if self._s3_slot is not None:
            # a Spike 3 run has no restartgame.sh of its own (that one asks
            # the Spike 2 rig of the same number): Stop, then Start again
            self.log("[emulate] restarting the Spike 3 game: it stops and "
                     "starts again.")
            self._restart_wait = 40
            self.stop()
            return True
        self.log("[emulate] restarting the game; the game window and the "
                 "playfield stay open.")
        self._rebooting = True
        self._cancel_prepare = False
        self._paint_run_btn()
        self._boot_begin(lambda n: Spike2Boot(n, restart=True))
        ran, wanted = self._run_ovr, self._overrides_wanted()
        if ran is not None and ran[0] != self._card():
            ran = None      # another card is picked now: this run's stays as is
        picks = self._see_picks()           # PAD-2289: what a restart with the edits gets

        def run():
            fallback = False
            try:
                if ran is not None:
                    took = self._restart_edits(ran, wanted)
                    self._post(self._boot_ahead)
                    if took is not True:
                        if took is False:       # the game plays on as it was
                            self._post(self._boot_kept)
                        self._post(self._rebooted, took is None)
                        return
                    self._see_ran = picks
                out = self._run(self._reboot_cmd(), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
                for line in (out.stdout or b"").decode(
                        "utf-8", "replace").splitlines():
                    if line.strip():
                        self._log("[emulate] " + line)
                fallback = out.returncode == 3
                if out.returncode not in (0, 3):
                    self._post(self._boot_clear)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] restart failed: %s" % exc)
                fallback = True
            self._post(self._rebooted, fallback)

        self._thread(run)
        return True

    def _restart_edits(self, ran, wanted):
        """PAD-2281: the edits made since Start, prepared for the game about
        to restart while the old one still plays. True: ask the run to restart
        with them. False: they could not be prepared (the log says why) or
        Cancel was pressed, and the game is left running. None: this run was
        launched without what they need, so it takes a Stop and a Start."""
        _card, selector, launched = ran
        extra = []
        if wanted is not None:
            extra = self._prepare_overrides(*wanted, selector=selector)
            if extra is None or self._cancel_prepare:
                self._log("[emulate] the game was not restarted.")
                return False
        if extra == launched:
            return True
        self._log("[emulate] the edits you turned on or off since Start need "
                  "a new start.")
        return None

    def _rebooted(self, fallback):
        """After restartgame.sh: the button back, or - when the run did not
        take the request - the old Restart, Stop and then Start."""
        self._rebooting = False
        if fallback and not (self._starting or self._stopping) \
                and (self._last_up or self._launched()):
            self.log("[emulate] stopping the game and starting it again.")
            self._restart_wait = 40
            self.stop()
            return
        self._paint_run_btn()

    def _follow_restart_req(self):
        """The playfield window's Restart game (PAD-735): it cannot stop and
        start the run itself (Stop closes it), so it leaves a request beside
        the volume file, one per rig, and this poll acts on it. A request
        older than RESTART_REQ_S is from a run that is gone and is dropped."""
        age = self._take_req(restart_req_file)
        if age is None or age > RESTART_REQ_S:
            return
        if self.restart():
            self.log("[emulate] (asked for by the playfield window)")

    def _take_req(self, name):
        """A playfield window's request file, taken (removed) - its age in
        seconds, or None with none there. Looked for under this app's rig
        AND the rig its Spike 3 run is on: an app on rig 0 runs Spike 3 on
        rig 1 (``slot or 1``), and the window names its files by its own rig
        (PAD-1198: Restart game and Stop from a Spike 3 window went unread)."""
        from ...core import rigslot
        rigs = [rigslot.slot()]
        s3 = getattr(self, "_s3_slot", None)
        if s3 is not None and s3 not in rigs:  # parity: dispatch, each era has its own rig
            rigs.append(s3)
        got = None
        for n in rigs:
            path = name(n)
            try:
                age = time.time() - os.stat(path).st_mtime
                os.remove(path)
            except OSError:
                continue
            got = age if got is None else min(got, age)
        return got

    def _follow_stop_req(self):
        """The playfield window's Stop emulator, or its X (PAD-1198): the
        same request-file shape as Restart game. Acted on only while this
        tab's run is up and not already stopping - a request left by a
        window that closed with its run (or older than RESTART_REQ_S) ends
        nothing, least of all the next run."""
        age = self._take_req(stop_req_file)
        if age is None or age > RESTART_REQ_S or self._stopping:
            return False
        if not (self._last_up or self._launched()
                or self._s3_slot is not None):
            return False
        self.log("[emulate] stopping: asked for by the playfield window")
        self.stop()
        return True

    def _restart_when_down(self):
        """After a Try-it or Restart game Stop: Start once the rig says
        nothing is up."""
        if not self._restart_wait:
            return
        if self._stopping or self._last_up or self._launched():
            self._restart_wait -= 1
            if self._restart_wait > 0:
                self._after(500, self._restart_when_down)
            else:
                self.log("[emulate] the game did not stop in time to start "
                         "it again; press Start emulator when it has.")
                self._paint_run_btn()
            return
        self._restart_wait = 0
        self.start()

    def _rig_layer_up(self):
        """Every rig the same (PAD-305): rig N >= 1 is the ordinary rig seen
        through its own layer (padpath.sh RIG SLOTS), and that layer is
        mounted by the run itself, AFTER the preparation - so a mode install
        (this project's modes, a Modes tab Try it) found no rootfs on a rig
        that had never run, and after a WSL restart wrote into the bare
        mount point, which the run's mount then hid.  The layer goes up here,
        before anything is prepared (``slot.sh up N``, root, a no-op when it
        is up).  True when it is up or there is nothing to mount."""
        n = rig.slot_up_cmd()
        if n is None:
            return True
        try:
            r = self._run(n, capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            self._log("[emulate] the rig's own layer could not be mounted: %s"
                      % exc)
            return False
        said = ((r.stdout or b"") + (r.stderr or b"")).decode(
            "utf8", "replace").strip()
        if r.returncode != 0:
            self._overrides_refuse("This rig could not be set up for the run: "
                                   "%s" % (said[-400:] or "exit %d" % r.returncode))
            return False
        if "mounted:" in said:
            self._log("[emulate] " + said.splitlines()[-1])
        return True

    def _poll_soon(self):
        if self._poll_job is not None:
            self.ctx.loop.after_cancel(self._poll_job)
            self._poll_job = None
        self._schedule_poll(250)

    def _offer_wsl_restart(self):
        if self._resetting or self._stopped:
            return
        if not compat.messagebox.askyesno(
                "Stop emulator",
                "The emulator did not stop cleanly.\n\n"
                "Some of its processes are stuck in a way that cannot be "
                "fixed from inside WSL - Windows is holding on to processes "
                "that are already dead.  They will keep the emulator looking "
                "half-running and may block the next start.\n\n"
                "Restarting WSL clears them.  This closes EVERYTHING running "
                "in WSL, not just the emulator.  Nothing on disk is lost, "
                "and WSL starts again by itself the next time it is used.\n\n"
                "Restart WSL now?"):
            self.log("[emulate] leftovers kept; press Stop again for this "
                     "offer, or run `wsl --shutdown` yourself when ready")
            return
        self._restart_wsl("clearing stuck emulator processes")

    @rpc
    def restart_wsl(self):
        """“Restart WSL…” (Windows only)."""
        if sys.platform != "win32":
            return False
        if self._resetting or self._starting or self._stopping:
            return False
        if not rig.rig_available():
            return False
        if self._last_up:
            compat.messagebox.showinfo(
                "Restart WSL",
                "Stop the emulator first.\n\n"
                "This restarts WSL, which would kill the running game without "
                "letting it shut down cleanly.")
            return False
        if not compat.messagebox.askyesno(
                "Restart WSL",
                "Restart WSL?\n\n"
                "This is the cure for two things the emulator cannot fix "
                "itself:\n\n"
                "  • an emulator window left on screen that will not close. "
                "Its X button does nothing because nothing is behind it any "
                "more.\n"
                "  • crackly or stuttery sound, which is usually WSL's audio "
                "link to Windows going bad after a long session.\n\n"
                "This closes EVERYTHING running in WSL, not just the "
                "emulator. Nothing on disk is lost, and WSL starts again by "
                "itself the next time it is used.\n\n"
                "Restart WSL now?"):
            return False
        self._restart_wsl("rebuilding the audio path and window link",
                          pre_kill=True)
        return True

    @rpc
    def reset_windows(self):
        """“Reset windows”: forget where the game window and the virtual
        playfield were."""
        if self._winresetting or self._starting or self._stopping:
            return False
        if not rig.rig_available():
            return False
        if self._last_up:
            compat.messagebox.showinfo(
                "Reset windows",
                "Stop the emulator first.\n\n"
                "The emulator saves where its windows are as you move them, "
                "and again when it closes — so resetting now would be undone "
                "at the end of this run.")
            return False
        if not compat.messagebox.askyesno(
                "Reset windows",
                "Forget where the emulator windows were?\n\n"
                "The next time you start the emulator, the game window and "
                "the virtual playfield open at their default position and "
                "size.\n\n"
                "Use this when a window has ended up off the screen — after "
                "unplugging a second monitor, for example — and cannot be "
                "dragged back.\n\n"
                "Nothing else is affected: no save state, no setting, and no "
                "running game.\n\n"
                "Reset the window positions now?"):
            return False
        self._winresetting = True
        self.set(winreset_enabled=False)

        def run():
            try:
                out = self._run(self._cmd("winreset.sh"),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
                for line in out.stdout.decode("utf-8",
                                              "replace").splitlines():
                    if line.strip():
                        self._log("[emulate] " + line.strip())
                if out.returncode == 0:
                    msg = rig.forget_playfield_pos()
                    if msg:
                        self._log("[emulate] " + msg)
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] reset windows failed: %s" % exc)
            finally:
                self._winresetting = False
                self._post(self._paint_buttons)

        self._thread(run)
        return True

    # ------------------------------------------------------------------
    # PAD-811: the game display
    # ------------------------------------------------------------------
    def _display_paint(self):
        """The Game display control: padisplay's setting, the monitors as
        they are now, and the line that says what the two make."""
        mod = padisplay_mod()
        if mod is None:
            self.set(gdisp=None)
            return
        try:
            s = mod.load(mod.CONF)
            mons = physical(mod.monitors)
            text = mod.describe(s, mons)
        except Exception:                                # noqa: BLE001
            log.exception("game display")
            self.set(gdisp=None)
            return
        opts = [{"value": str(m["n"]),
                 "label": "%d - %dx%d%s" % (m["n"], m["w"], m["h"],
                                            " (main)" if m["primary"] else "")}
                for m in mons]
        n = int(s.get("monitor") or 1)
        if not any(m["n"] == n for m in mons):
            opts.append({"value": str(n), "label": "%d - not connected" % n})
        win = dict(DISPLAY_WINDOW, **{k: s[k] for k in DISPLAY_WINDOW if k in s})
        self.set(gdisp=dict(win, mode=s["mode"], monitor=str(n),
                            border=bool(s.get("border")), mons=opts,
                            text=text))

    @rpc
    def display_set(self, key, value):
        """One change to the game display, saved at once: a running game's
        window follows it within half a second."""
        mod = padisplay_mod()
        if mod is None:
            return False
        s = mod.load(mod.CONF)
        try:
            if key == "mode":
                if value not in mod.MODES:
                    return False
                if s["mode"] == "free" and value != "free":
                    s["border"] = False         # a new choice starts borderless
                if value == "window" and s["mode"] != "window":
                    # full screen's line holds the monitor's size: start
                    # from the machine's own screen instead
                    s.update(DISPLAY_WINDOW)
                s["mode"] = value
            elif key == "monitor":
                s["monitor"] = max(1, int(value))
            elif key == "border":
                s["border"] = bool(value)
            elif key in DISPLAY_WINDOW:
                v = int(float(value))
                s[key] = max(64, v) if key in ("w", "h") else v
            else:
                return False
        except (TypeError, ValueError):
            self._display_paint()               # the field shows what holds
            return False
        try:
            physical(mod.save, s, mod.CONF)
        except OSError as exc:
            self._log("[emulate] game display not saved: %s" % exc)
            return False
        self._display_paint()
        self._log("[emulate] game display: %s" % (self.get("gdisp") or {}).get("text", ""))
        return True

    def _restart_wsl(self, why, pre_kill=False):
        self._resetting = True
        self.set(fixaud_enabled=False)
        self._set("state", "Restarting WSL…")

        def run():
            try:
                if pre_kill:
                    self._run(self._kill_cmd(), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=60)
                self._log("[emulate] restarting WSL: %s" % why)
                out = self._run(["wsl.exe", "--shutdown"],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
                for line in out.stdout.decode("utf-8",
                                              "replace").splitlines():
                    if line.strip():
                        self._log("[emulate] " + line)
                self._log("[emulate] WSL is down; it restarts by itself on "
                          "next use. Start the emulator again when ready.")
            except Exception as exc:                     # noqa: BLE001
                self._log("[emulate] WSL restart failed: %s" % exc)
            finally:
                self._resetting = False
                self._post(self._setup_after_restart)

        self._thread(run)

    def _look_for_window(self):
        """Once for each run this tab started: say so when the game is up and
        Windows shows no window of it (PAD-2646)."""
        proc = self._proc
        if proc is None or proc is self._window_asked or not wslg_windows.can_look():
            return
        self._window_asked = proc

        def run():
            if wslg_windows.wait_shown(
                    re.compile(r".* - Stern Spike \d emulator"),
                    stop=lambda: self._stopping or self._stopped or self._proc is not proc) is False:
                self._log("[emulate] %s Stop the emulator, press Restart WSL on this page, then start it again."
                          % wslg_windows.NOT_SHOWN)

        self._thread(run)

    def _setup_after_restart(self):
        self._paint_buttons()
        if self._stopped:
            return
        self.log("[emulate] checking what the restart left behind: the "
                 "kernel's 32-bit ARM handler only survives one on a distro "
                 "that boots systemd.")
        self._setup_restart_check = True
        self._setup_check()

    def shutdown_sync(self):
        """App quit: take down the run THIS app started (blocking, bounded),
        and nothing else.

        It used to stop whatever the status poll saw on the rig - "a
        terminal-started run too" - and on rig 0 that is also a session's
        hidden run, which an app from main has no lease to be refused by
        (PAD-253, David: "when i close the dev pad app, it should not kill
        all rigs, only the emulation window it spawns (if done) itself").
        Its own playfield window closes either way."""
        self._elog_win.shutdown()
        # PAD-2596: the hidden game that waits for the Service menu tab
        self._menu_end(wait=3 if self._menushot else 20)
        if not (self._launched() or self._started_here):
            self._close_playfield(grace=3)
            return
        if not rig.rig_available():
            self._close_playfield(grace=3)
            return
        self._stopped = True
        try:
            self._run(self._kill_cmd(), stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=25)
        except Exception:                                # noqa: BLE001
            pass
        self._close_playfield(grace=3)

    # ------------------------------------------------------------------
    # the status poll
    # ------------------------------------------------------------------
    def _schedule_poll(self, ms=None):
        if self._stopped or no_rig():
            return
        if ms is None:
            if not self._polled_once:
                ms = 700
            elif self._boot_poll_ms():
                ms = self._boot_poll_ms()       # PAD-2348: each step as it comes
            elif self._last_up:
                ms = self.POLL_MS
            elif not self._tab_visible():
                # idle and off screen (PAD-1457): nobody sees the reading
                ms = self.POLL_HIDDEN_MS
            else:
                ms = self.POLL_IDLE_MS
        self._poll_job = self._after(ms, self._poll)

    def _tab_visible(self):
        try:
            return self.window.current_tab_key() == self.key
        except Exception:                                # noqa: BLE001
            return True

    def _rig_asleep(self):
        """True when the rig's distro is certainly not running, so no game
        is either: answered WITHOUT wsl.exe while the WSL VM is down, and
        with a list that never starts anything while it is up (PAD-1457).
        The status call it saves would have booted WSL every poll."""
        if sys.platform != "win32":
            return False
        try:
            from ...core import wsl_up
            if not wsl_up.vm_running():
                return True
            if self._last_up:
                return False            # its game is running: so is WSL
            if wsl_up.running_distros() is None:
                return False            # WSL could not say: ask as before
            return not wsl_up.distro_running(runtime.distro_for("spike2"))
        except Exception:                                # noqa: BLE001
            return False

    #: status checks in a row that got no answer in time while a game is up, before the game counts as gone
    SILENT_POLLS = 6
    _silent = 0

    def _keeps_quiet(self, late):
        """PAD-2711: True when a check that ran out of time leaves the tab as it was. On a PC busy with other work the
        rig can take longer to answer than the check waits, and no answer is not "the game ended"."""
        self._silent = self._silent + 1 if late else 0
        return bool(late and self._last_up and self._silent < self.SILENT_POLLS)

    def _poll(self):
        self._poll_job = None
        if self._stopped or no_rig():
            return
        if sys.platform == "darwin" and self._docker != "ok":
            self._docker_ticks += 1
            if self._docker_ticks % 5 == 1:
                self._docker_check()
            if self._docker is not None:
                self._polled_once = True
                self._schedule_poll()
                return
        if self._setup_busy:
            self._schedule_poll()
            return
        if not rig.rig_available():
            self._polled_once = True
            self._schedule_poll()
            return
        if self._poll_busy:
            self._schedule_poll()
            return
        self._poll_busy = True
        # PAD-2596: the Service menu tab's hidden run is not a game this tab
        # shows, and a status asked while it ran may arrive after it ended
        menu_was_up = self._menu_up()

        def run():
            late = False
            if self._rig_asleep():
                from ...core import wsl_up
                info, rt = wsl_up.asleep_info(), None
            else:
                try:
                    # as root: the rig is told apart from the others by a
                    # read only root can make (rig.status_cmd, PAD-496)
                    out = self._run(rig.status_cmd(),
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=20)
                    text = out.stdout.decode("utf-8", "replace")
                except subprocess.TimeoutExpired:
                    text, late = "", True
                except Exception:                        # noqa: BLE001
                    text = ""
                info = rig.parse_status(
                    "state=off\nprocs=0" if menu_was_up or self._menu_up()
                    else text)
                try:
                    rt = runtime.status()
                except Exception:                        # noqa: BLE001
                    rt = None
            # WHO HOLDS THE OTHER RIGS (core/rigslot.py): file reads on the
            # Windows side, no WSL call, so it rides this poll for free.
            try:
                from ...core import rigslot
                rigs = rigslot.board()
            except Exception:                            # noqa: BLE001
                rigs = []
            merger = getattr(self, "_clip_merger", None)
            if merger is not None:
                try:
                    merger.poll()
                except Exception:                        # noqa: BLE001
                    pass
            if self._stopped:
                self._poll_busy = False
                return

            def apply_and_release():
                self._poll_busy = False
                if self._keeps_quiet(late):
                    return
                self._polled_once = True
                self._runtime_apply(rt)
                self._apply(info)
                if not info.get("_wsl_asleep"):
                    # WSL is up now: what app start put off is free
                    if getattr(self, "_setup_deferred", False):
                        self._setup_check()
                    if self._spike3_probed is None:
                        self._spike3_kick()
                self._follow_audio_ctl()
                self._follow_restart_req()
                self._follow_stop_req()
                self.set(rigs=rigs)
            self._post(apply_and_release)

        self._thread(run)
        self._schedule_poll()

    # -- PAD-2348: the start as steps (boot_show.py, plugins/stern/boot_steps.py)
    BOOT_PHASES = rig.EMULATE_PHASES

    def _boot_ahead(self):
        """The edits are ready, or the card is copied: on to the start."""
        if self._boot is not None:
            self._boot.before_over()
            self._boot_paint()

    def _boot_line(self, serial, line):
        """One of the run's own lines (the reader thread's, posted here)."""
        if serial == self._launch_serial and self._boot is not None and self._boot.line(line):
            self._boot_paint()
            self._boot_state()

    def _boot_kept(self):
        """A Restart game that did not happen: the old game is still there."""
        if self._boot is not None:
            self._boot.restart = False
            self._boot.ready()
            self._boot_paint()

    def _boot_run_over(self, serial, rc):
        """The run this tab started has ended."""
        if serial != self._launch_serial:
            return
        if rc and self._boot_under_way() and not self._stopping:
            self._boot_fail("The game did not start.")
        elif self._boot is None or not self._boot.failed:
            self._boot_clear()

    def _boot_status(self, info):
        """A poll's answer, to the steps."""
        b = self._boot
        if b is None or self._stopping:
            return
        label = rig.state_text(info)[0]
        if b.status(info, stuck=label if _state_kind(label) == "warn" else ""):
            self._boot_paint()

    def _boot_state(self):
        """While a start is under way the State row says what its step says:
        the rig's own word is "Not running" until the game is up, and names
        a boot that is about to be dropped when the saved one loads."""
        if self._boot_under_way() and self._preparing is None and self._copying is None:
            self._set("state", self._boot.words)

    def _push_copy(self, text, pct):
        if self._boot is not None:
            self._boot.before(boot_steps.COPY, text, pct)
            self._boot_paint()
        self._set("state", text)
        self.set(state_tip=self._copying_tip)
        self._footer("copy", pct, text)

    def _paint_footer(self, info=None):
        if getattr(self, "_s3_slot", None) is not None:
            # a Spike 3 run paints its own steps (s3prog.py); the Spike 2
            # status poll sees no Spike 2 game and would paint "idle"
            foot = getattr(self, "_s3_foot", None)
            self._boot_phases()
            if not self._boot_footer() and foot:
                self._footer(*foot)
            return
        info = info if info is not None else self._last_info
        preparing = self._preparing is not None and not self._stopping
        copying = self._copying is not None and not self._stopping
        self._boot_phases()
        if self._boot_footer():
            pass                        # PAD-2348: the start's own steps
        elif preparing:
            self._footer("copy", self._preparing_pct, self._preparing)
        elif copying:
            self._footer("copy", self._copying_pct, self._copying)
        elif info and info.get("running") == "1":
            st_label, _hint = rig.state_text(info)
            st = info.get("state")
            if st in ("attract", "running"):
                self._footer("run", None, st_label)
                self._look_for_window()
            else:
                # PAD-744: the steps inside Boot and Node boards (bootprog.py)
                try:
                    pct = int(info.get("boot_pct", ""))
                except ValueError:
                    pct = None
                self._footer("techalerts" if st == "techalerts" else "boot",
                             pct, st_label)
        else:
            self._footer("idle")

    def _paint_buttons(self):
        up = self._last_up
        busy = self._starting or self._stopping
        ok = rig.rig_available()
        self.set(fixaud_enabled=not (up or busy or self._resetting or not ok),
                 winreset_enabled=not (up or busy or self._winresetting
                                       or not ok))

    def _apply(self, info):
        try:
            self._apply_inner(info)
        except Exception:                                # noqa: BLE001
            log.exception("emulate status apply")

    def _apply_inner(self, info):
        self._last_info = info
        label, hint = rig.state_text(info)
        copying = self._copying is not None and not self._stopping
        preparing = self._preparing is not None and not self._stopping
        if preparing:
            label = self._preparing
        elif copying:
            label = self._copying
        elif self._s3_label:            # a Spike 3 run: the rig's status
            label = self._s3_label      # (watch.sh's) knows nothing of it
        self.set(state_tip=(self._preparing_explain() if preparing else
                            (self._copying_tip if copying else hint)) or "")
        self._boot_status(info)
        self._set("state", label)
        self._boot_state()
        # a start that failed keeps its reason on show until the next Start
        self._hint(self._start_error if not self._last_up else "")
        self._paint_footer(info)

        procs = info.get("procs", "0")
        self._set("procs", "%s running%s" % (
            procs, "  (all stopped)" if procs == "0" else ""))
        if info.get("running") == "1":
            self._set("cpu", "%s%% of one core, %s MB"
                      % (info.get("cpu", "?"), info.get("rss", "?")))
            host, host_tip = rig.renderer_text(info)
            self.set(host_tip=host_tip)
            self._set("host", host)
            pcm = info.get("pcm")
            if pcm is None:
                self._set("audio", "not sampled")
            else:
                drop = info.get("drop", "0")
                self._set("audio", "%s frames played, %s dropped%s" % (
                    pcm, drop, "" if drop == "0" else "   <-- dropping"))
        else:
            self.set(host_tip="")
            for k in ("cpu", "host", "audio"):
                self._set(k, "—")

        tok = info.get("saves_mtime")
        if tok is not None and tok != self._saves_token:
            self._saves_token = tok
            self.slots_refresh()
        if (self._launch_slot and not self._loading
                and info.get("running") == "1"):
            slot, self._launch_slot = self._launch_slot, None
            self._after(4000, self._slot_load, slot)

        busy = self._starting or self._stopping
        up = info.get("running") == "1" or procs != "0"
        if self._last_up and not up:
            self._vnc_opened = False
            self._started_here = False
            if self._boot is not None and self._boot.done:
                self._boot_clear()      # the game was closed
            self._tell_run_ended(self._launch_serial)
        if (sys.platform == "darwin" and up and self._started_here
                and not self._vnc_opened):
            self._vnc_opened = True
            try:
                self._popen(["open", STERN_BOX_VNC_URL])
                self.log("[emulate] opening the picture in Screen "
                         "Sharing (VNC password: pinball)")
            except Exception:                            # noqa: BLE001
                pass
        changed = up != self._last_up
        self._last_up = up
        if up:
            self._up_seen = True        # PAD-2227: this start came up
        self.set(up=up)
        if changed:
            self._gms_running_changed()
            self._hdv_running_changed()
            self._pad_sync()
        # a watch.sh this tab launched counts as up for the ONE button, so a
        # poll sampled before the rig saw it cannot offer Start again
        self._run_label(up or self._launched(), busy)
        self._paint_buttons()


TAB = EmulateTab
