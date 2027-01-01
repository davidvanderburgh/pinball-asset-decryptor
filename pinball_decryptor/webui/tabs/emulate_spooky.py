"""Emulate Spooky tab: run a Spooky Pinball game on this PC from its update
file - the games the rig runs (``emulate_spooky_core.SUPPORTED``), which the
page names.

Built on the American Pinball tab (webui/tabs/emulate_ap.py), the template
every maker's Emulate tab follows (David, PAD-266: "We want the volume and the
ball feed and everything to look consistent between the manufacturers"):

* THIN: every step of the launch (unpack, board, game) lives in
  ``tools/spooky_emu/watch.sh``.  This service starts it (and cancels it),
  stops it, and polls ``status.sh`` - the same keys as AP's.
* The machine is a WINDOW of its own - AP's virtual playfield
  (``tools/ap_emu/appf.py``, the Stern window's page) pointed at this rig's
  board by ``tools/spooky_emu/spkpf.py``: the keys, the service buttons,
  BALLS (Plunge, Drain, Reset balls), Pause and the Volume bar.  It opens
  once the game is in attract, reopens on request, and closes on Stop (its
  stdin is the tab's pipe) or when the game ends.
* Sound is always on; Volume / Mute follow live through the control file
  every Emulate tab shares (``tools/spooky_emu/spkvol.py`` holds the game's
  stream at that level).
* A Cache window (AP's) shows and deletes the builds unpacked in the app's
  Linux.

Exports ``spooky_emulate_file_var`` (the run logic persists it per project)
and answers ``emulate_shutdown`` (the app-quit fan-out).
"""

import collections
import os
import subprocess
import sys
import threading
import time

from pinball_decryptor.webui import rig as _rig
from .. import compat
from ...core import rigslot, timesync
from .. import emulate_spooky_core as spk
from .. import gamepad_inapp
from ..emulate_jjp_common import (RigTabMixin, rig_off, audio_ctl_file,
                                  windows_python,
                                  share_distro)
from ..box_saves import BoxSavesMixin
from ..emulate_project import PlayProjectMixin
from ..emulate_playlog import Keep
from ..save_slots import REWIND_TIP
from .base import TabService, rpc
from ..emulate_replay import SpookyMachineReplayMixin
from ...plugins.spooky.boot_steps import PinheckBoot, SpookyBoot

INTRO = ("Run a Spooky Pinball game on this PC. Supported: %s. The "
         "emulator stands in for the machine's controller board and gives the "
         "game a window, sound and every switch. The DMD games (Jetsons, "
         "Domino's, Rob Zombie) run from their update zip in a window of "
         "their own, without the app's Linux.\n"
         "Pick the machine's update file, or one the Write tab built, to play "
         "a mod before it goes on a USB stick."
         % ", ".join(spk.supported_names()))

FILE_TIP = ("The game's update file, named as the machine wants it "
            "(v….beetlejuice, v….scooby, ….ed, ….looney, tcm-….pkg, "
            "code_H78.pkg, code_UM.pkg, rm-gamecode-….pkg, "
            "ac-gamecode.pkg; for the DMD games the zip as Spooky ships it: "
            "Jetsons_Code.zip, DOM_v6.zip, rzupdate_V26.zip). It is only read: "
            "the emulator unpacks it once and keeps it, so the next start is "
            "quicker.")

VOLUME_TIP = ("The game's sound on this PC - Volume and Mute follow at once, "
              "while the game plays (the same knob every Emulate tab shares). "
              "The game's own volume is in its service menu.")

SWITCHES_TIP = ("The virtual playfield, as on the American Pinball and Stern "
                "Emulate tabs: every switch, the keyboard, the service "
                "buttons and the balls (Plunge, Drain, Reset balls), Pause "
                "and the volume.")

#: The status grid (label, key into the values _apply computes) - AP's.
CELLS = (
    ("Game", "title"),
    ("Version", "version"),
    ("Switches", "switches"),
    ("Window", "window"),
    ("Memory", "rss"),
    ("Uptime", "uptime"),
)


class EmulateSpookyTab(PlayProjectMixin, BoxSavesMixin, RigTabMixin, SpookyMachineReplayMixin, TabService):
    ns = "emulate_spooky"
    key = "Emulate Spooky"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = ("spooky_emulate_file_var",)

    LOG_PREFIX = "Spooky: "
    #: the Sound and video log (webui/emulate_playlog.py)
    PLAYLOG = "spooky"
    PHASES = spk.PHASES
    POLL_MS = spk.POLL_MS
    POLL_IDLE_MS = spk.POLL_IDLE_MS
    POLL_FIRST_MS = spk.POLL_FIRST_MS

    # save states (webui/box_saves.py)
    SLOTS_LOG = "Spooky"
    BOX_RIGS = "spooky"
    #: off: its Unity games are too heavy for the processor to draw at full speed
    SAVES_DEFAULT = False
    #: a game with a dot-matrix display goes back without save states (tools/pinheck_emu/rewind.py)
    REWIND_NEEDS_SAVES = False
    REWIND_TIP = REWIND_TIP.format(where="playfield or switch window's") + (
        " A game with a dot-matrix display can always go back; the others have to be started with Allow save states.")
    _box_core = spk

    def _cannot_save(self):
        # (the pinHeck games are a window of this PC's own Python: nothing for criu to freeze)
        return ("The DMD games can't be saved: they run in a window of their own, "
                "without the emulator that keeps save states."
                if self._pinheck_up() else super()._cannot_save())

    def __init__(self, window):
        super().__init__(window)
        self.spooky_emulate_file_var = self.var("file")
        self._init_rig_state()
        self._starting = False
        self._cancelling = False
        self._mr_init()     # PAD-1806: Replay a machine game (emulate_replay.py)
        #: the virtual playfield (spkpf.py), when this app opened one
        self._sw_proc = None
        #: a pinHeck DMD game's window (tools/pinheck_emu/window.py): the
        #: game runs in it, so while it is open that game is the run
        self._ph_proc = None
        self._ph_coils = collections.deque(maxlen=40)   # fired since the controller last looked
        self._ph_title = ""
        self._ph_waits = False          # the project's changes are being prepared for one
        self._ph_t0 = 0.0
        #: the Cache window: open?, its entries by name, the selection
        self._cache_open = False
        self._cache_entries = {}
        self._cache_sel = []
        ok = spk.rig_available()
        if not ok:
            note = ("The Spooky emulator is missing from tools/spooky_emu - "
                    "this install looks incomplete.")
        elif not spk.platform_ok():
            ok = False
            note = ("The Spooky emulator runs through WSL on Windows and in a "
                    "Linux container on macOS, so it is not available here.")
        else:
            note = ""
        self._init_box_saves()
        self._init_project(self.spooky_emulate_file_var)    # PAD-2770
        self.set(intro=INTRO, file_tip=FILE_TIP, volume_tip=VOLUME_TIP,
                 switches_tip=SWITCHES_TIP, supported=spk.supported_names(),
                 platform=sys.platform, rig_ok=ok,
                 go_label="Start", go_enabled=ok, busy=False, go_busy=False,
                 starting=False,
                 state_label="Checking…", state_hint="", tone="",
                 cells=[{"label": lbl, "key": k, "value": "—"}
                        for lbl, k in CELLS],
                 note=note, up=False, ready=False, game="", cache=None)
        self._project_show()
        self._start_polling()

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def _rig_ready(self):
        return spk.can_run()

    def on_manufacturer(self, mfr):
        self._pad_sync()
        if getattr(self, "_visible", False):
            self._schedule_poll()
        else:
            self._restore_default_phases()

    def on_show(self):
        self._project_show()
        self._show_own_phases()
        self._reload_volume()
        if self._polled_once and not self._busy:
            self._footer_from_info()
        elif not self._busy:
            self._footer_now("idle")
        self._poll_on_show()

    def _pad_rig(self):
        return spk, "spooky", {}

    def _pad_open(self):
        if self._pinheck_up():          # its window is this app's own child: no rig to run a helper beside
            return gamepad_inapp.InApp(gamepad_inapp.PinheckGame(self._ph_proc, self._ph_coils),
                                       gamepad_inapp.PinheckFeel)
        return super()._pad_open()

    def on_close(self):
        self._stopped = True
        self._pad_stop()
        self._cancel_poll()

    def file_path(self):
        """This tab's own update file, else the one picked on Select card
        (the Extract input) when it is one the emulator runs - a card already
        picked must not be asked for again."""
        own = (self.spooky_emulate_file_var.get() or "").strip()
        if own:
            return own
        card = getattr(self.window, "extract_input_var", None)
        try:
            path = (card.get() or "").strip() if card is not None else ""
        except Exception:                                  # noqa: BLE001
            path = ""
        return path if spk.supported_file(path) else ""

    # ------------------------------------------------------------------
    # the page's calls
    # ------------------------------------------------------------------
    @rpc
    def browse(self):
        path = self.window.ask_open(
            "spooky_emulate_file", "Select a Spooky game update file",
            [("Spooky game update", spk.FILE_PATTERNS), ("All files", "*.*")],
            initialdir=self.window._initialdir_for(self.file_path()))
        if path:
            self.spooky_emulate_file_var.set(os.path.normpath(path))
        return path or ""

    @rpc
    def toggle(self):
        """Start / Stop - and Cancel while a start is in flight."""
        if self._starting and not self._cancelling:
            return self.cancel()
        if self._busy:
            return False
        if self._last_up:
            self._stop_async()
        else:
            self._start_async()
        return True

    @rpc
    def cancel(self):
        """End the start in flight: tools/spooky_emu/cancel.sh ends watch.sh
        and everything it started, drops a half-unpacked build and stops any
        game that had come up."""
        if not self._starting or self._cancelling:
            return False
        self._cancelling = True
        self._project_cancel()
        self._set_go("Canceling…", False)
        self._log("Spooky: canceling the start…")
        if self._ph_waits:              # a DMD game's: no rig has anything to end
            return True

        def work():
            try:
                out = subprocess.run(
                    spk.rig_cmd_root("cancel.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log("Spooky: " + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log("Spooky: cancel failed: %s" % exc)

        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-cancel").start()
        return True

    @rpc
    def switches(self):
        """Open (or bring back) the virtual playfield for the running game."""
        if rig_off() or not self._last_up or self._pinheck_up():
            return False
        info = dict(self._info)

        def work():
            self._open_switches(info)
        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-switches").start()
        return True

    def launch_file(self, path, pad_overlay=""):
        """Start the rig on *path*, exactly as the Start button.  *pad_overlay* (PAD-1417: the
        Modes tab's Try it) is a folder of PAD's mode runtime and modes the run puts at the
        game's uptest/pad and preloads, as an update PAD wrote would (run_game.sh)."""
        path = (path or "").strip()
        if not path or self._busy:
            return False
        self._pad_overlay = pad_overlay or ""
        self.spooky_emulate_file_var.set(path)
        try:
            self._start_async()             # reads it before any worker starts
        finally:
            self._pad_overlay = ""          # a refused start leaves nothing for the next one
        return True

    # ------------------------------------------------------------------
    # the Cache window (AP's): the builds unpacked in the app's Linux, and
    # deleting them (tools/spooky_emu/cache.sh)
    # ------------------------------------------------------------------
    CACHE_HINT = ("Deleting frees the space now: a build is unpacked again on "
                  "its next Start - nothing is lost (settings and high scores "
                  "are kept apart).")

    @rpc
    def open_cache(self):
        if not spk.can_run():
            return False
        if self._cache_open:
            return True
        self._cache_open = True
        self._cache_sel = []
        self.set(cache={"head": "Reading the cache…", "rows": [], "sel": [],
                        "busy": True, "hint": self.CACHE_HINT})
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
    def cache_refresh(self):
        if not self._cache_open:
            return False
        self._cache_sel = []
        self._cache_patch(head="Reading the cache…", busy=True, sel=[])
        if rig_off():
            self._post(self._cache_show, ([], None))
            return True

        def work():
            try:
                out = subprocess.run(
                    spk.rig_cmd_root("cache.sh", "--list"),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                text = out.stdout.decode("utf-8", "replace")
            except Exception:                              # noqa: BLE001
                text = ""
            self._post(self._cache_show, spk.parse_cache(text))

        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-cache").start()
        return True

    def _cache_show(self, result):
        if not self._cache_open:
            return
        from ..emulate_core import human_size
        entries, disk = result
        self._cache_entries = {e["name"]: e for e in entries}
        running = (self._info.get("build") or "") if self._last_up else ""
        rows = [{"name": e["name"], "label": spk.cache_label(e),
                 "size": human_size(e["kb"]),
                 "used": time.strftime("%Y-%m-%d %H:%M",
                                       time.localtime(e["used"]))
                 if e["used"] else "—",
                 "src": ("running now" if e["name"] == running else e["src"])}
                for e in entries]
        total = sum(e["kb"] for e in entries)
        if not entries:
            head = "Nothing is cached - the next Start unpacks the game."
        else:
            head = "%d item%s — %s" % (len(entries),
                                       "" if len(entries) == 1 else "s",
                                       human_size(total))
            if disk:
                head += " · %s free of %s (the app's Linux)" % (
                    human_size(disk[0]), human_size(disk[1]))
        self._cache_patch(head=head, rows=rows, busy=False, sel=[],
                          hint=self.CACHE_HINT)

    @rpc
    def cache_select(self, names):
        self._cache_sel = [n for n in (names or []) if n in self._cache_entries]
        self._cache_patch(sel=list(self._cache_sel))
        return len(self._cache_sel)

    @rpc
    def cache_delete(self):
        names = list(self._cache_sel)
        if not self._cache_open or not names or rig_off():
            return False
        from ..emulate_core import human_size
        freed = sum(self._cache_entries.get(n, {}).get("kb", 0) for n in names)
        if not compat.messagebox.askyesno(
                "Delete cached items",
                "Delete %d item%s, freeing about %s?\n\nA running game's "
                "build is kept." % (len(names), "" if len(names) == 1 else "s",
                                    human_size(freed))):
            return False
        self._cache_patch(busy=True, hint="Deleting…")

        def work():
            try:
                out = subprocess.run(
                    spk.rig_cmd_root("cache.sh", "--drop", *names),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=600, creationflags=_rig.CREATE_FLAGS)
                for line in out.stdout.decode("utf-8", "replace").splitlines():
                    if line.startswith("refused="):
                        self._log("Spooky: cache: kept %s" % line[8:])
                    elif line.startswith("dropped "):
                        self._log("Spooky: cache: deleted %s" % line[8:])
            except Exception as exc:                       # noqa: BLE001
                self._log("Spooky: cache delete failed: %s" % exc)
            self._post(self.cache_refresh)

        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-cache-drop").start()
        return True

    # ------------------------------------------------------------------
    # the virtual playfield
    # ------------------------------------------------------------------
    def _switch_window_cmd(self, info):
        """spkpf.py's command line for the running game, or None."""
        table = (info or {}).get("switches_json")
        py = windows_python()
        if not table or not py:
            return None
        # --parent-pipe: the window closes itself when this app closes its
        # stdin (_close_switches)
        cmd = [py, os.path.join(spk.rig_dir(), "spkpf.py"), "--parent-pipe",
               "--slot", info.get("slot") or "0",
               # the status bar's VOL / Mute: the same control file as this tab's
               "--audio-ctl", audio_ctl_file()]
        # the default distro's name when the app's runtime is not in use
        distro = share_distro(spk.rig_distro())
        if distro:
            # the table lives in the app's Linux; Windows reads it through
            # the distro's share
            cmd += ["--distro", distro, "--table",
                    "\\\\wsl.localhost\\%s%s" % (distro, table.replace("/", "\\"))]
        else:
            cmd += ["--table", table]
        return cmd

    def _open_switches(self, info=None):
        if rigslot.hidden():
            # a session's app runs hidden: no window on the desktop, this
            # one included (PAD-309)
            self._log("Spooky: a hidden run opens no playfield window "
                      "(PAD_HIDDEN=0 in this app's environment shows it).")
            return False
        if spk.in_box():
            return self._open_box_screen(info)
        if self._sw_proc is not None and self._sw_proc.poll() is None:
            return True
        if info is None or not info.get("switches_json"):
            info = self._read_status()
        cmd = self._switch_window_cmd(info or {})
        if not cmd:
            self._log("Spooky: could not open the virtual playfield (no Python "
                      "to run it with, or the game is not running).")
            return False
        try:
            self._sw_proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=_rig.CREATE_FLAGS,
                env=self._window_env())
            return True
        except Exception as exc:                           # noqa: BLE001
            self._sw_proc = None
            self._log("Spooky: could not open the virtual playfield: %s" % exc)
            return False

    def _open_box_screen(self, info=None):
        """macOS (PAD-953): the game and its virtual playfield are windows on
        the container's screen, which Screen Sharing shows.  The playfield
        is started IN the box (spkbox.sh playfield), beside the game; Stop
        removes the box and both with it."""
        if info is None or not info.get("switches_json"):
            info = self._read_status()
        table = (info or {}).get("switches_json")
        if table:
            try:
                out = subprocess.run(
                    spk.rig_cmd("playfield", table,
                                env=["PAD_AUDIO_CTL=%s" % audio_ctl_file()]),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=60, creationflags=_rig.CREATE_FLAGS)
                if out.returncode:
                    self._log("Spooky: could not open the virtual playfield: "
                              + out.stdout.decode("utf-8", "replace").strip())
            except Exception as exc:                       # noqa: BLE001
                self._log("Spooky: could not open the virtual playfield: %s"
                          % exc)
        else:
            self._log("Spooky: no switch table for this game - the virtual "
                      "playfield will not open.")
        try:
            subprocess.Popen(["open", spk.BOX_VNC_URL],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            self._log("Spooky: opening the game in Screen Sharing (VNC "
                      "password: pinball) - the game and its virtual "
                      "playfield side by side.")
        except Exception as exc:                           # noqa: BLE001
            self._log("Spooky: open %s in Screen Sharing to see the game "
                      "(%s)." % (spk.BOX_VNC_URL, exc))
        return True

    #: how long the window gets to close itself before it is killed
    SW_CLOSE_S = 4.0

    def _close_switches(self, wait=False):
        """Close the virtual playfield, as the AP tab does: closing its stdin
        asks it to close its window and quit; if it has not within
        SW_CLOSE_S, its whole process tree goes."""
        proc, self._sw_proc = self._sw_proc, None
        if proc is None or proc.poll() is not None:
            return

        def work():
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
                proc.wait(timeout=self.SW_CLOSE_S)
                return
            except Exception:                              # noqa: BLE001
                pass
            _kill_tree(proc)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True,
                             name="pad-spooky-switches-close").start()

    # ------------------------------------------------------------------
    # start / stop
    # ------------------------------------------------------------------
    def _set_go(self, label=None, enabled=None):
        kw = {}
        if label is not None:
            kw["go_label"] = label
        if enabled is not None:
            kw["go_enabled"] = bool(enabled)
        kw["busy"] = self._busy
        kw["go_busy"] = self._go_busy
        kw["starting"] = self._starting
        self.set(**kw)

    def _start_async(self):
        if self._refuse_off():
            return
        # PAD-2770: the open project's changes over its original, unless the Modes tab's Try it is what starts
        job = None if getattr(self, "_pad_overlay", "") else self._project_job()
        if job is False:
            return
        path = job.original if job else self.file_path()
        if not path:
            compat.messagebox.showinfo(
                "Emulate",
                "Pick a game's update file first - the machine's own, or one "
                "the Write tab built.\n\n"
                "Supported: %s." % ", ".join(spk.supported_names()))
            return
        if not spk.supported_file(path):
            compat.messagebox.showinfo(
                "Emulate",
                "%s is not an update of a Spooky game the emulator runs - "
                "it tells them apart by the file's name, as the machine "
                "does.\n\nSupported: %s."
                % (os.path.basename(path), ", ".join(spk.supported_names())))
            return
        if not os.path.isfile(path):
            compat.messagebox.showinfo("Emulate", "There is no file at\n%s"
                                       % path)
            return
        if spk.is_pinheck(path):
            if job and not spk.in_box():
                self._start_pinheck_project(path, job)
                return
            # PAD-1422: a Try it from the Modes tab is the modes PRG, for this start only
            prg = getattr(self, "_pad_overlay", "") or ""
            self._pad_overlay = ""
            self._start_pinheck(path, prg if prg.lower().endswith(".prg") else "")
            return
        self._busy = True
        self._see_rig_starting()         # PAD-2289: whose run this is
        # No spinner on the button while starting: it is the Cancel button
        # now, and the footer ladder shows the progress.
        self._go_busy = False
        self._starting = True
        self._cancelling = False
        self._started_here = True
        self._boot_begin(SpookyBoot)
        self._set_go("Cancel", True)

        # PAD-1417: a Try it from the Modes tab, for this start only
        pad = getattr(self, "_pad_overlay", "") or ""
        self._pad_overlay = ""
        overlay = ["SPK_PAD_OVERLAY=%s" % _rig.wsl_path(pad)] if pad else []

        def work():
            try:
                if pad:
                    self._log("Spooky: with your custom modes (Modes tab, Try it): %s" % pad)
                self._log("Spooky: starting %s (a first start unpacks the "
                          "update - a few minutes; then the game loads for "
                          "a minute or two)." % os.path.basename(path))
                if spk.in_box():
                    self._log("Spooky: on a Mac the game runs in a Linux "
                              "container; the very first start also builds "
                              "it and downloads the games' Python.")
                timesync.quiet_clocks_async(self._log)   # PAD-1307: the clock
                project = self._project_env(job)
                if project is None:
                    self._project_stopped()
                    return
                rc = self._run_streaming(
                    spk.rig_cmd_root(
                        "watch.sh", _rig.wsl_path(path),
                        # sound always on: Volume / Mute follow live through
                        # the control file (spkvol.py), so unmuting a game
                        # started muted works
                        # the rig board names the run by its title
                        # (PAD-296); the file's name says which
                        env=["PAD_VISIBLE=1", "PAD_AUDIO=1",
                             "PAD_AUDIO_CTL=%s" % _rig.wsl_path(audio_ctl_file()),
                             "PAD_TITLE=%s" % spk.title_of(path)]
                        + overlay + self._saves_env() + project + self._plog_env()
                        + rigslot.board_env() + rigslot.quiet_env()),
                    timeout=1800)
                if self._cancelling:
                    self._started_here = False
                    self._log("Spooky: start canceled.")
                    self._post(self._boot_clear)
                elif self._start_over(rc, spk.EXIT_TEXT.get(rc, "")):
                    self._open_switches()
                    self._tell_window(self._window_shown())
            except Exception as exc:                       # noqa: BLE001
                self._start_broke(exc)
            finally:
                self._project_end(job)
                self._release()

        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-start").start()

    # ------------------------------------------------------------------
    # the pinHeck DMD games (PAD-320): no WSL, no rig - the game runs in a
    # window of its own on this PC's Python (tools/pinheck_emu/window.py)
    # ------------------------------------------------------------------
    def _start_pinheck_project(self, path, job):
        """PAD-2770: a DMD game with the open project's changes: they are prepared first, then its window opens."""
        self._busy = self._starting = self._ph_waits = True
        self._cancelling = False
        self._boot_begin(PinheckBoot)
        self._set_go("Cancel", True)

        def work():
            project = None
            try:
                project = self._project_env(job, here=True)
                if project is None:
                    self._project_stopped()
            except Exception as exc:                       # noqa: BLE001
                self._start_broke(exc)
            self._post(ready, project)

        def ready(project):
            self._ph_waits = self._busy = self._starting = False
            go = project is not None and not self._cancelling
            self._cancelling = False
            folder = project[0].split("=", 1)[1] if project else ""
            if not (go and self._start_pinheck(path, project=folder, job=job)):
                self._project_end(job)
            self._set_go(enabled=spk.can_run())
            self._poll_now()

        threading.Thread(target=work, daemon=True, name="pad-spooky-project").start()

    def _start_pinheck(self, path, prg="", project="", job=None):
        if spk.in_box():
            # Their window runs on a Python of this computer's own, which
            # the Mac app does not have (it is one frozen program).
            self._log("Spooky: %s, one of the DMD games, runs on Windows "
                      "and Linux; on a Mac the emulator runs every other "
                      "title in the list." % spk.title_of(path))
            return False
        if rigslot.hidden():
            self._log("Spooky: a hidden run opens no window, and a DMD game "
                      "runs in its window (PAD_HIDDEN=0 in this app's "
                      "environment shows it).")
            return False
        py = windows_python()
        if not py or not spk.pinheck_available():
            self._log("Spooky: could not start %s - no Python to run its "
                      "window with, or tools/pinheck_emu is missing."
                      % spk.title_of(path))
            return False
        self._plog_new_run()
        try:
            self._ph_proc = subprocess.Popen(
                spk.pinheck_cmd(py, path, audio_ctl_file(), prg, bool(self.PLAYLOG), project),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=_rig.CREATE_FLAGS,
                env=dict(os.environ, **dict(e.split("=") for e in self._rewind_env())))
        except Exception as exc:                           # noqa: BLE001
            self._ph_proc = None
            self._log("Spooky: could not start %s: %s" % (spk.title_of(path), exc))
            return False
        self._ph_title = spk.title_of(path)
        self._ph_t0 = time.time()
        self._started_here = True
        if job is None:
            self._boot_begin(PinheckBoot)
        threading.Thread(target=self._read_pinheck, args=(self._ph_proc, job), daemon=True,
                         name="pad-spooky-pinheck-out").start()
        if prg:
            self._log("Spooky: with your custom modes (Modes tab, Try it): %s" % prg)
        self._log("Spooky: %s runs in its own window - the display, the "
                  "buttons, every switch and the sound. Its first start "
                  "unpacks the update once; a first boot of Domino's or Rob "
                  "Zombie asks for a restart (the window's Power cycle)."
                  % self._ph_title)
        self._poll_now()
        return True

    def _plog_sync(self):
        if not self._pinheck_up():                         # a DMD game says what it plays itself (_read_pinheck)
            super()._plog_sync()

    def _pinheck_up(self):
        return self._ph_proc is not None and self._ph_proc.poll() is None

    def _read_pinheck(self, proc, job=None):
        """Read what the window prints until it closes: its first lines are
        the start's steps, and a pipe nobody empties would stop the game."""
        last, heard = "", Keep(None, self._plog_file())
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("pad play "):               # PAD-2754: the Sound and video log's rows
                if proc is self._ph_proc:
                    heard.line(raw.strip()[9:])
                continue
            if line.startswith("pad coil "):
                if proc is self._ph_proc:
                    self._ph_coils.append(line[9:])
                continue
            last = line or last
            self._post(self._pinheck_line, proc, last)
        self._project_end(job)              # the window read the changes when it opened
        self._post(self._pinheck_ended, proc, last)

    def _pinheck_line(self, proc, line):
        if proc is self._ph_proc:
            self._boot_line(line)

    def _pinheck_ended(self, proc, last):
        if proc is self._ph_proc and self._boot_under_way():
            self._log("Spooky: %s closed while starting. %s" % (self._ph_title, last))
            self._boot_fail("The game closed before it came up. The log says why.")

    def _pinheck_info(self):
        secs = int(time.time() - self._ph_t0)
        return {"wsl": "1", "running": "1", "pinheck": "1",
                "attract": "0" if self._boot_under_way() else "1",
                "title_name": self._ph_title, "uptime_s": str(secs),
                "window": "its own", "switches": "64 + cabinet",
                "version": ""}

    def _close_pinheck(self, wait=False):
        proc, self._ph_proc = self._ph_proc, None
        if proc is None or proc.poll() is not None:
            return

        def work():
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
                proc.wait(timeout=self.SW_CLOSE_S)
                return
            except Exception:                              # noqa: BLE001
                pass
            _kill_tree(proc)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True,
                             name="pad-spooky-pinheck-close").start()

    def _stop_async(self):
        if self._refuse_off():
            return
        if self._pinheck_up():
            self._started_here = False
            self._close_pinheck()
            self._boot_clear()
            self._log("Spooky: %s stopped (its settings and high scores are "
                      "kept)." % self._ph_title)
            self._poll_now()
            return
        self._busy = True
        self._go_busy = True
        self._started_here = False
        self._set_go("Stopping…", False)
        self._boot_clear()
        self._close_switches()

        def work():
            try:
                out = subprocess.run(
                    spk.rig_cmd_root("stop.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log("Spooky: " + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log("Spooky: stop failed: %s" % exc)
            finally:
                self._release()

        threading.Thread(target=work, daemon=True,
                         name="pad-spooky-stop").start()

    def _release(self):
        def done():
            self._busy = False
            self._go_busy = False
            self._starting = False
            self._cancelling = False
            self._set_go(enabled=spk.can_run())
            self._poll_now()
        self._post(done)

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def _read_status(self):
        if self._pinheck_up():
            self._boxed = False
            return self._pinheck_info()
        self._ph_proc = None
        return self._box_status()

    def _footer_from_info(self):
        if self._last_up:
            self._footer_now("run", None, "Game running")
        else:
            self._footer_now("idle")

    def _apply(self, info):
        self._info = info
        was_up = self._last_up
        self._last_up = info.get("running") == "1"
        if was_up and not self._last_up:
            # the game ended (its window's X, or it quit): so does its window
            self._started_here = False
            self._close_switches()
        up = self._last_up
        ready = up and info.get("attract") == "1"
        label, hint = spk.state_text(info)
        tone = "ok" if ready else (
            "warn" if label in ("WSL not answering", "Docker not answering")
            else "")
        rss = int(info.get("rss_kb") or 0)
        secs = int(info.get("uptime_s") or 0)
        game = spk.game_name(info) if up else ""
        values = {
            "title": game or "—",
            "version": (info.get("version") or "—") if up else "—",
            "switches": (info.get("switches") or "—") if up else "—",
            "window": (info.get("window") or "—").replace("x", " × ")
            if up else "—",
            "rss": ("%.1f GB" % (rss / 1048576.0)) if up and rss else "—",
            "uptime": ("%d:%02d" % (secs // 60, secs % 60)) if up and secs
            else "—",
        }
        kw = dict(state_label=label, state_hint=hint, tone=tone,
                  cells=[{"label": lbl, "key": k, "value": values.get(k, "—")}
                         for lbl, k in CELLS],
                  note="" if spk.can_run() else self.get("note"),
                  up=up, ready=ready, game=game,
                  pinheck=info.get("pinheck") == "1")
        if not self._busy:
            kw["go_label"] = "Stop" if up else "Start"
            kw["go_enabled"] = spk.can_run()
            self._footer_from_info()
        kw["busy"] = self._busy
        kw["go_busy"] = self._go_busy
        kw["starting"] = self._starting
        self.set(**kw)
        self._slots_follow(info)


    # ------------------------------------------------------------------
    # app quit
    # ------------------------------------------------------------------

    def emulate_shutdown(self):
        """App-quit hook: stop the game this app started (bounded), and
        nothing else - a run it merely saw is somebody else's."""
        self._stopped = True
        self._cancel_poll()
        self._close_switches(wait=True)
        self._close_pinheck(wait=True)
        if rig_off() or not spk.can_run():
            return
        if not self._started_here or not (self._last_up or self._busy):
            return
        try:
            subprocess.run(spk.rig_cmd_root("stop.sh"), timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_rig.CREATE_FLAGS)
        except Exception:                                  # noqa: BLE001
            pass

    shutdown_sync = emulate_shutdown


def _kill_tree(proc):
    """Kill *proc* and everything it started (the window's Edge)."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=15, creationflags=_rig.CREATE_FLAGS)
        else:
            proc.kill()
    except Exception:                                      # noqa: BLE001
        pass


TAB = EmulateSpookyTab
