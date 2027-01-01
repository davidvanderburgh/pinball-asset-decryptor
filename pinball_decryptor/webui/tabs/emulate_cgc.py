"""Emulate CGC tab: run a Chicago Gaming game on this PC from its card or
installer image - Medieval Madness, Attack From Mars, Monster Bash and Cactus
Canyon on tools/cgc_emu, Pulp Fiction on tools/cgcpf_emu.  The file picked
says which (``emulate_cgc_core.kinds_to_try``); the rest of the tab is the same.

Built on the Pinball Brothers tab (webui/tabs/emulate_pb.py: two rigs, one
tab), itself on the American Pinball one, the template every maker's follows:

* THIN: every step of the launch lives in the rig's ``watch.sh``.  This
  service starts it (and cancels it), stops it, and polls ``status.sh``.
* Set up emulator… installs or updates the app's own Linux.  There is nothing
  else to download: a game runs on its own card's libraries.
* The picture is a window the rig opens (``tools/cgc_emu/cgcview.py``), fed
  from the game's framebuffer; it takes the keys too.  The switch window is
  AP's virtual playfield pointed at this rig (``tools/cgc_emu/cgcpf.py``).
* Sound is always on; Volume / Mute follow live through the control file
  every Emulate tab shares.

Exports ``cgc_emulate_file_var`` (the run logic persists it per project) and
answers ``emulate_shutdown`` (the app-quit fan-out).
"""

import os
import subprocess
import sys
import threading
import time

from pinball_decryptor.webui import rig as _rig
from .. import compat, wslg_windows
from ...core import rigslot, runtime, timesync
from .. import emulate_cgc_core as cgc
from .. import macbox
from .. import runtime_prompt as _runtime_ui
from ...plugins.cgc.boot_steps import CgcBoot
from ..emulate_jjp_common import (RigTabMixin, rig_off, audio_ctl_file,
                                  windows_python,
                                  share_distro)
from ..save_slots import SaveSlotsMixin
from .base import TabService, rpc

INTRO = ("Run a Chicago Gaming game on this PC. Supported: %s. The emulator "
         "runs the machine's own program and stands in for its boards, so "
         "every switch, lamp and coil works.\n"
         "Pick the game's installer or card image, one from Chicago Gaming or "
         "one you built with this app." % ", ".join(cgc.supported_names()))

FILE_TIP = ("The game's installer or card image (.img). It is only read: the "
            "emulator unpacks it once, so the next start is quicker.")

VOLUME_TIP = ("The game's sound on this PC - Volume and Mute follow at once, "
              "while the game plays (the same knob every Emulate tab shares). "
              "The game's own volume is in its service menu.")

SWITCHES_TIP = ("Opens the virtual playfield: every switch and lamp, the "
                "keyboard, the service buttons, the balls (Plunge, Drain, "
                "Reset balls), Pause and the volume.")

STATES_TIP = ("A save state keeps the running game as it is, mid-ball too, and goes "
              "back to it later.\n\n"
              "• Save now stops the game for a second or two and writes "
              "up to 200 MB.\n"
              "• Load puts the saved game in place of the running one, or "
              "starts it when none is running. Scores, credits and "
              "adjustments go back to what they were at the save.\n"
              "• Saves stay on disk until you delete them. A save needs its "
              "game's card to be unpacked still: if you deleted it in the "
              "Cache window, start that card once first.")

NO_STATES_PF = "Pulp Fiction can't be saved: its emulator has no save states."
NO_STATES_MAC = "Save states work on Windows only. On a Mac the game can't be saved."

#: The status grid (label, key into the values _apply computes) - AP's,
#: with the board's ball count.
CELLS = (
    ("Game", "title"),
    ("Balls", "balls"),
    ("Switches", "switches"),
    ("Lamps lit", "lamps"),
    ("Window", "window"),
    ("Memory", "rss"),
    ("Uptime", "uptime"),
)


class EmulateCGCTab(SaveSlotsMixin, RigTabMixin, TabService):
    ns = "emulate_cgc"
    key = "Emulate CGC"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = ("cgc_emulate_file_var",)
    PLAYLOG = "cgc"                      # the Sound and video log: webui/emulate_playlog.py
    PLAYLOG_CLIPS = False                # a CGC project has no clips

    # What another maker's tab on the same kind of rig changes (Pedretti's,
    # webui/tabs/emulate_pedretti.py).
    core = cgc
    #: the setting the picked file is kept under
    FILE_KEY = "cgc_emulate_file"
    #: the maker's key in webui/macbox.py
    BOX = "cgc"
    THREAD = "pad-cgc"
    DEFAULT_KIND = "cgc"
    BOOT = CgcBoot
    MAKER = "Chicago Gaming"
    INTRO, FILE_TIP = INTRO, FILE_TIP
    NOT_HERE = ("The Chicago Gaming emulator runs on Windows and on a Mac. "
                "It does not run on a Linux computer.")
    MISSING = ("The Chicago Gaming emulator is missing from tools/cgc_emu or "
               "tools/cgcpf_emu - this install looks incomplete.")
    PICK_FIRST = "Pick the game's installer or card image (.img) first."
    BROWSE = ("Select a Chicago Gaming image",
              [("Chicago Gaming installer or card image", "*.img"),
               ("All files", "*.*")])

    LOG_PREFIX = "CGC: "
    SLOTS_LOG = "CGC"
    SAVE_STATES = True      # the rig can freeze a game: save states
    WARM_START = True       # and start it from its last boot
    PLAYFIELD = True        # it has a virtual playfield window
    CELLS = CELLS
    VOLUME_TIP = VOLUME_TIP
    #: what a start says in the log, when it is not the usual ("" = the usual)
    START_LOG = ""
    SLOTS_LIST = "cgcslots.sh"
    SLOTS_SAVE = "cgcsavestate.sh"
    SLOTS_LOAD = "cgcrestorestate.sh"
    SLOTS_LOAD_NEEDS_GAME = False
    PHASES = cgc.PHASES
    POLL_MS = cgc.POLL_MS
    POLL_IDLE_MS = cgc.POLL_IDLE_MS
    POLL_FIRST_MS = cgc.POLL_FIRST_MS

    def __init__(self, window):
        super().__init__(window)
        self.file_var = self.var("file")
        setattr(self, self.FILE_KEY + "_var", self.file_var)
        self._init_rig_state()
        #: the rig the tab polls and drives: "cgc" or "cgcpf" (Pulp Fiction)
        #: - the picked file's, except while a game runs (``_poll_kind``)
        self._kind = self.DEFAULT_KIND
        self._starting = False
        self._cancelling = False
        self._setting_up = False
        self._init_slots()
        #: Try it's folder of mode libraries, for the next start only
        self._mods_dir = ""
        self._room = False              # PAD-2616: the drawn room's start, for the next one only
        #: the virtual playfield (cgcpf.py), when this app opened one
        self._sw_proc = None
        #: the Cache window: open?, its entries by name, the selection
        self._cache_open = False
        self._cache_entries = {}
        self._cache_sel = []
        ok = self.core.rig_available()
        if not ok:
            note = self.MISSING
        elif not self.core.platform_ok():
            ok = False
            note = self.NOT_HERE
        else:
            note = ""
        self.set(intro=self.INTRO, file_tip=self.FILE_TIP, volume_tip=self.VOLUME_TIP,
                 switches_tip=SWITCHES_TIP, playfield=self.PLAYFIELD, supported=self.core.supported_names(),
                 title_note="",
                 platform=sys.platform, rig_ok=ok,
                 go_label="Start", go_enabled=ok, busy=False, go_busy=False,
                 starting=False,
                 state_label="Checking…", state_hint="", tone="",
                 cells=[{"label": lbl, "key": k, "value": "—"}
                        for lbl, k in self.CELLS],
                 note=note, up=False, ready=False, game="", cache=None,
                 setup_msg="", setup_btn=False, setup_label=self.core.SETUP_LABEL,
                 setup_enabled=True,
                 tips={"states": STATES_TIP, "rewind": self.REWIND_TIP}, slots=[], save_states=self.SAVE_STATES,
                 slots_enabled=ok and self.SAVE_STATES and not self.core.in_box(),
                 slots_sum="" if not ok else NO_STATES_MAC if self.core.in_box()
                 else "The saves appear once the app's Linux answers.")
        self._start_polling()

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def _rig_ready(self):
        return self.core.can_run()

    def on_manufacturer(self, mfr):
        self._pad_sync()
        if getattr(self, "_visible", False):
            self._schedule_poll()
        else:
            self._restore_default_phases()

    def on_show(self):
        self._show_own_phases()
        self._reload_volume()
        if self._polled_once and not self._busy:
            self._footer_from_info()
        elif not self._busy:
            self._footer_now("idle")
        self._poll_on_show()

    def _pad_rig(self):
        kind = self._info.get("_kind") or self._kind
        return self.core, kind, {"kind": kind}

    def on_close(self):
        self._stopped = True
        self._pad_stop()
        self._cancel_poll()

    def file_path(self):
        """This tab's own image, else the one picked on Select card
        (the Extract input) when it is one the emulator runs - a file already
        picked must not be asked for again."""
        own = (self.file_var.get() or "").strip()
        if own:
            return own
        card = getattr(self.window, "extract_input_var", None)
        try:
            path = (card.get() or "").strip() if card is not None else ""
        except Exception:                                  # noqa: BLE001
            path = ""
        return path if self.core.supported_file(path) else ""

    def _poll_kind(self):
        """The rig to poll: the running game's while one runs (or starts),
        else the picked file's - the WPC remakes' when nothing is picked.  An
        image whose name says nothing keeps the rig that was last asked:
        ``_read_status`` looks at the other one too."""
        if not (self._last_up or self._busy):
            path = self.file_path()
            kind = self.core.kind_of(path)
            if kind or not self.core.kinds_to_try(path):
                self._kind = kind or self.DEFAULT_KIND
        return self._kind

    # ------------------------------------------------------------------
    # the page's calls
    # ------------------------------------------------------------------
    @rpc
    def browse(self):
        path = self.window.ask_open(
            self.FILE_KEY, *self.BROWSE,
            initialdir=self.window._initialdir_for(self.file_path()))
        if path:
            self.file_var.set(os.path.normpath(path))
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
        """End the start in flight: the rig's cancel.sh ends watch.sh and
        everything it started, drops a half-unpacked build and stops any
        game that had come up."""
        if not self._starting or self._cancelling:
            return False
        self._cancelling = True
        self._set_go("Canceling…", False)
        self._log(self.LOG_PREFIX + "canceling the start…")
        kind = self._kind

        def work():
            try:
                out = subprocess.run(
                    self.core.rig_cmd_root("cancel.sh", kind=kind),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log(self.LOG_PREFIX + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log(self.LOG_PREFIX + "cancel failed: %s" % exc)

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-cancel").start()
        return True

    @rpc
    def switches(self):
        """Open (or bring back) the virtual playfield for the running game."""
        if rig_off() or not self._last_up:
            return False
        info = dict(self._info)

        def work():
            self._open_switches(info)
        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-switches").start()
        return True

    def launch_file(self, path, mods_dir=None, room=False):
        """Start the rig on *path*, exactly as the Start button; *mods_dir*
        (the Modes tab's Try it) is a folder of mode libraries the game loads
        (``PAD_MODS``), for this start only. *room* (PAD-2616): the game says its
        moments for the Room lights page's drawn room, modes or none."""
        path = (path or "").strip()
        if not path or self._busy:
            return False
        self._mods_dir, self._room = mods_dir or "", bool(room)
        self.file_var.set(path)
        self._start_async()
        return True

    # ------------------------------------------------------------------
    # Set up emulator…: the app's own Linux, when it is missing or out of date
    # ------------------------------------------------------------------
    @rpc
    def setup(self):
        """Set up emulator…: install or update the app's own Linux (the
        shared runtime_prompt ladder, with its consent for a replace)."""
        if (self._setting_up or rig_off() or self.core.in_box()
                or not self.core.platform_ok()):
            return False
        if self._busy or self._last_up:
            self._log(self.LOG_PREFIX + "the game is running - stop it first.")
            return False
        rt = (self._info or {}).get("_rt")
        steps = []
        if rt in ("absent", "stale") and _runtime_ui.can_install():
            steps.append("%s the Linux this app runs its emulators in "
                         "(PAD-Runtime, a one-time download)"
                         % ("Install" if rt == "absent" else "Update"))
        if not steps:
            return False
        if not compat.messagebox.askyesno(
                "Set up the emulator",
                "This will:\n\n" + "\n\n".join("  •  " + x for x in steps)
                + "\n\nIt takes a few minutes; you can watch it in the log. "
                  "Nothing on the Windows side is touched, and nothing is "
                  "removed.\n\nGo ahead?"):
            return False
        self._setting_up = True
        self._busy = True
        self.set(setup_enabled=False, setup_label=self.core.SETUP_BUSY)
        self._set_go(enabled=False)
        say = lambda m: self._log(self.LOG_PREFIX + "%s" % m)              # noqa: E731
        pct = {"at": -10}

        def progress(done, total):
            if total and int(done * 100 / total) >= pct["at"] + 10:
                pct["at"] = int(done * 100 / total)
                say("downloading… %d%% of %d MB"
                    % (pct["at"], total // (1024 * 1024)))

        def ask():
            return bool(self.ctx.loop.call(_runtime_ui.ask_before_replacing))

        def work():
            try:
                state = _runtime_ui.ensure(say=say, progress=progress, ask=ask)
                runtime.invalidate()
                say("the emulator is set up." if state == "ready"
                    else "the emulator's Linux is not set up.")
            except Exception as exc:                       # noqa: BLE001
                say("setup failed: %s" % exc)
            finally:
                self._setting_up = False

                def done():
                    self.set(setup_enabled=True, setup_label=self.core.SETUP_LABEL)
                self._post(done)
                self._release()

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-setup").start()
        return True

    # ------------------------------------------------------------------
    # the Cache window (AP's): the games unpacked in the app's Linux, both
    # rigs' in one list, and deleting them (cache.sh)
    # ------------------------------------------------------------------
    CACHE_HINT = ("Deleting frees the space now. The game is unpacked again on "
                  "its next Start. Settings and high scores are kept.")

    @rpc
    def open_cache(self):
        if not self.core.can_run():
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
            # Pulp Fiction's rig's names carry "cgcpf:" (cache_delete sends
            # each name to its own rig)
            entries, disk = [], None
            for kind in self.core.KINDS:
                try:
                    out = subprocess.run(
                        self.core.rig_cmd_root("cache.sh", "--list", kind=kind),
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        timeout=120, creationflags=_rig.CREATE_FLAGS)
                    text = out.stdout.decode("utf-8", "replace")
                except Exception:                          # noqa: BLE001
                    text = ""
                got, d = self.core.parse_cache(text)
                for e in got:
                    if kind == "cgcpf":
                        e["name"] = "cgcpf:" + e["name"]
                    entries.append(e)
                disk = disk or d
            self._post(self._cache_show, (entries, disk))

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-cache").start()
        return True

    def _cache_show(self, result):
        if not self._cache_open:
            return
        from ..emulate_core import human_size
        entries, disk = result
        self._cache_entries = {e["name"]: e for e in entries}
        running = (self._info.get("build") or "") if self._last_up else ""
        rows = [{"name": e["name"], "label": self.core.cache_label(e),
                 "size": human_size(e["kb"]),
                 "used": time.strftime("%Y-%m-%d %H:%M",
                                       time.localtime(e["used"]))
                 if e["used"] else "—",
                 "src": ("running now" if e["name"] == running
                         else e["src"].replace("+", " + "))}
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

        by_rig = {self.DEFAULT_KIND: [n for n in names if not n.startswith("cgcpf:")],
                  "cgcpf": [n[6:] for n in names if n.startswith("cgcpf:")]}

        def work():
            for kind, drop in by_rig.items():
                if not drop:
                    continue
                try:
                    out = subprocess.run(
                        self.core.rig_cmd_root("cache.sh", "--drop", *drop, kind=kind),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        timeout=600, creationflags=_rig.CREATE_FLAGS)
                    for line in out.stdout.decode("utf-8",
                                                  "replace").splitlines():
                        if line.startswith("refused="):
                            self._log(self.LOG_PREFIX + "cache: kept %s" % line[8:])
                        elif line.startswith("dropped "):
                            self._log(self.LOG_PREFIX + "cache: deleted %s" % line[8:])
                except Exception as exc:                   # noqa: BLE001
                    self._log(self.LOG_PREFIX + "cache delete failed: %s" % exc)
            self._post(self.cache_refresh)

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-cache-drop").start()
        return True

    # ------------------------------------------------------------------
    # the virtual playfield
    # ------------------------------------------------------------------
    def _switch_window_cmd(self, info):
        """cgcpf.py's command line for the running game, or None."""
        table = (info or {}).get("switches_json")
        py = windows_python()
        if not table or not py:
            return None
        # --parent-pipe: the window closes itself when this app closes its
        # stdin (_close_switches)
        cmd = [py, self.core.playfield_script(), "--parent-pipe",
               "--slot", info.get("slot") or "0",
               # the status bar's VOL / Mute: the same control file as this tab's
               "--audio-ctl", audio_ctl_file()]
        cmd += ["--rig", info.get("_kind") or self._kind]
        # the default distro's name when the app's runtime is not in use
        distro = share_distro(self.core.rig_distro())
        if distro:
            # the table lives in the app's Linux; Windows reads it through
            # the distro's share
            cmd += ["--distro", distro, "--table",
                    "\\\\wsl.localhost\\%s%s" % (distro, table.replace("/", "\\"))]
        else:
            cmd += ["--table", table]
        return cmd

    def _box_window_cmd(self, info):
        """The same window on a Mac: opened in the container, beside the
        game.  None when no game is running."""
        table = (info or {}).get("switches_json")
        if not table:
            return None
        kind = info.get("_kind") or self._kind
        return self.core.rig_cmd("playfield", "--slot", info.get("slot") or "0",
                           "--rig", kind, "--table", table, kind=kind,
                           env=["PAD_AUDIO_CTL=%s" % audio_ctl_file()])

    def _open_switches(self, info=None):
        if rigslot.hidden():
            # a session's app runs hidden: no window on the desktop, this
            # one included (PAD-309)
            self._log(self.LOG_PREFIX + "a hidden run opens no playfield window "
                      "(PAD_HIDDEN=0 in this app's environment shows it).")
            return False
        if self.core.in_box():
            if info is None or not info.get("switches_json"):
                info = self._read_status()
            return macbox.open_screen(self._log, self.LOG_PREFIX.rstrip(": "), self.BOX,
                                      self._box_window_cmd(info))
        if self._sw_proc is not None and self._sw_proc.poll() is None:
            return True
        if info is None or not info.get("switches_json"):
            info = self._read_status()
        cmd = self._switch_window_cmd(info or {})
        if not cmd:
            self._log(self.LOG_PREFIX + "could not open the virtual playfield (no Python "
                      "to run it with, or the game is not running).")
            return False
        try:
            self._sw_proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=_rig.CREATE_FLAGS, env=self._window_env())
            return True
        except Exception as exc:                           # noqa: BLE001
            self._sw_proc = None
            self._log(self.LOG_PREFIX + "could not open the virtual playfield: %s" % exc)
            return False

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
                             name=self.THREAD + "-switches-close").start()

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

    def _game_env(self, title=""):
        """The window, the sound and the rig board's name of a game this tab
        puts up, by a start or by a loaded save."""
        env = ["PAD_VISIBLE=1", "PAD_AUDIO=1",
               "PAD_AUDIO_CTL=%s" % _rig.wsl_path(audio_ctl_file())]
        # the rig board names the run by its title (PAD-296)
        if title:
            env.append("PAD_TITLE=%s" % title)
        return env + rigslot.board_env() + rigslot.quiet_env()

    # ------------------------------------------------------------------
    # save states (webui/save_slots.py)
    # ------------------------------------------------------------------
    def _slots_ok(self):
        # parity: Pulp Fiction's rig (cgcpf) runs as another user in a chroot, which criu does not freeze
        # parity: the Mac's container (tools/rigbox) has no criu
        return self.SAVE_STATES and self._kind != "cgcpf" and not self.core.in_box() and self.core.can_run()

    def _saves_env(self):
        """What a start takes so that the game can be saved."""
        return (["PAD_WARM=1"] if self.WARM_START else []) + self._rewind_env()    # PAD-2502: from the last boot, when it fits

    def _window_env(self):
        """The playfield window's environment (None: this app's)."""

    def _slots_cmd(self, *args):
        ref = args[1] if args[0] == self.SLOTS_LOAD else ""
        env = self._game_env(self._slot_game(ref.split("/", 1)[0])) if ref \
            else rigslot.board_env()
        env = env + self._rewind_env()
        return self.core.rig_cmd_root(*args, kind="cgc", env=env)

    def _running(self):
        return self._last_up

    def _slot_game(self, game):
        return self.core.RIG_TITLES.get(game, game)

    def _slot_load(self, ref):
        """The saved game takes the place of the running one: a start of its
        own, so Start waits for it and the playfield window opens again."""
        if self._busy or self._refuse_off():
            return
        self._busy = True
        self._go_busy = True
        self._set_go("Loading…", False)
        self._close_switches()
        self._plog_new_run()

        def work():
            try:
                if self._slot_run((self.SLOTS_LOAD, ref), "load") == 0:
                    self._started_here = True
                    self._open_switches()
                    self._tell_window(self._window_shown(
                        self._window_title(self._status_of(self._kind))))
            finally:
                self._release()

        threading.Thread(target=work, daemon=True,
                         name="pad-cgc-load").start()

    # PAD-2770: playing the open project.  Chicago Gaming's Write goes into a card image in place, so only a tab on
    # this one with webui/emulate_project.py's mixin (Pedretti Gaming) does anything here.
    def _project_job(self):
        return None

    def _project_env(self, job):
        return []

    def _project_stopped(self):
        pass

    def _project_end(self, job):
        pass

    def _start_async(self):
        # for this start only, also when it is refused below
        mods, self._mods_dir = self._mods_dir, ""
        room, self._room = self._room, False
        if self._refuse_off():
            return
        job = None if mods or room else self._project_job()
        if job is False:
            return
        path = job.original if job else self.file_path()
        if not path:
            compat.messagebox.showinfo(
                "Emulate",
                self.PICK_FIRST + "\n\nSupported: %s." % ", ".join(self.core.supported_names()))
            return
        if not os.path.isfile(path):
            compat.messagebox.showinfo("Emulate", "There is no file at\n%s"
                                       % path)
            return
        kinds = self.core.kinds_to_try(path)
        if not kinds:
            compat.messagebox.showinfo("Emulate", self.core.refusal(path))
            return
        self._kind = kinds[0]
        title = self.core.title_of(path) or self.MAKER
        self._busy = True
        self._see_rig_starting()         # PAD-2289: whose run this is
        # No spinner on the button while starting: it is the Cancel button
        # now, and the footer ladder shows the progress.
        self._go_busy = False
        self._starting = True
        self._cancelling = False
        self._started_here = True
        self._boot_begin(self.BOOT)
        self._set_go("Cancel", True)

        env = self._game_env(title)
        env += self._saves_env() + self._plog_env()
        if mods and os.path.isdir(mods):                # the Modes tab's Try it
            env.append("PAD_MODS=%s" % _rig.wsl_path(mods))
        if room:
            env.append("PAD_ROOM=1")

        def work():
            try:
                self._log((self.LOG_PREFIX + self.START_LOG if self.START_LOG
                           else self.LOG_PREFIX + "starting %s (a first start unpacks the game; "
                           "then it loads in under a minute)."
                           if self.core.in_box() or not self.WARM_START
                           else self.LOG_PREFIX + "starting %s (a first start unpacks the "
                           "game and boots it; later starts take a few "
                           "seconds).") % os.path.basename(path))
                if self.core.in_box():
                    self._log(self.LOG_PREFIX + macbox.FIRST_START)
                timesync.quiet_clocks_async(self._log)   # PAD-1307: the clock
                project = self._project_env(job)
                if project is None:
                    self._project_stopped()
                    return
                env.extend(project)
                mark = wslg_windows.new_mark()
                env.append("%s=%s" % (wslg_windows.RUN_MARK, mark))
                for kind in kinds:
                    self._kind = kind
                    cmd = self.core.rig_cmd_root(
                        "watch.sh", _rig.wsl_path(path), kind=kind, env=env)
                    rc = self._run_streaming(cmd, timeout=3600)
                    # 4: not this rig's game - the other one may know it
                    if rc != self.core.NOT_THIS_RIG or self._cancelling:
                        break
                shown = None
                if rc == 0 and not self._cancelling:
                    rc, shown = self._see_window(kind, cmd, mark)
                if self._cancelling:
                    self._started_here = False
                    self._log(self.LOG_PREFIX + "start canceled.")
                    self._post(self._boot_clear)
                elif self._start_over(rc, self.core.exit_text(rc)):
                    self._open_switches()
                    self._tell_window(shown)
            except Exception as exc:                       # noqa: BLE001
                self._start_broke(exc)
            finally:
                self._project_end(job)
                self._release()

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-start").start()

    def _window_title(self, info):
        return self.core.window_title(info)

    def _see_window(self, kind, cmd, mark):
        """The game *cmd* started (marked *mark*) is up: is its window on the
        Windows desktop?  If not, start the app's Linux and the game once
        more, when nothing else runs in there (PAD-2646).  Returns the start's
        exit code and what :func:`wslg_windows.wait_shown` says at the end."""
        if not wslg_windows.can_look():
            return 0, None
        title = self._window_title(self._status_of(kind))
        shown = self._window_shown(title)
        distro = self.core.rig_distro()
        if shown is not False or distro != runtime.DISTRO:
            return 0, shown
        self._log(self.LOG_PREFIX + "the game runs, but Windows is not showing its window.")
        other = ("this app's own work" if self.window.is_running()
                 else wslg_windows.busy(distro, mark))
        if self._cancelling:
            return 0, None
        if other:
            self._log(self.LOG_PREFIX + "the app's Linux was not restarted, because something else is running in "
                      "it (%s)." % other)
            return 0, False
        self._log(self.LOG_PREFIX + "restarting the app's Linux and starting the game again…")
        subprocess.run(self.core.rig_cmd_root("stop.sh", kind=kind),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120, creationflags=_rig.CREATE_FLAGS)
        if not self._cancelling:
            wslg_windows.restart_distro(distro)
        if self._cancelling:
            return 0, None
        rc = self._run_streaming(cmd, timeout=3600)
        if rc != 0 or self._cancelling:
            return rc, None
        shown = self._window_shown(title)
        if shown:
            self._log(self.LOG_PREFIX + "Windows shows the game's window now.")
        return 0, shown

    def _stop_async(self):
        if self._refuse_off():
            return
        self._busy = True
        self._go_busy = True
        self._started_here = False
        self._set_go("Stopping…", False)
        self._boot_clear()
        self._close_switches()
        kind = self._kind

        def work():
            try:
                out = subprocess.run(
                    self.core.rig_cmd_root("stop.sh", kind=kind),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log(self.LOG_PREFIX + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log(self.LOG_PREFIX + "stop failed: %s" % exc)
            finally:
                self._release()

        threading.Thread(target=work, daemon=True,
                         name=self.THREAD + "-stop").start()

    def _release(self):
        def done():
            self._busy = False
            self._go_busy = False
            self._starting = False
            self._cancelling = False
            self._set_go(enabled=self.core.can_run())
            self._poll_now()
        self._post(done)

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def _status_of(self, kind):
        # Pulp Fiction's status reads the game's memory, which takes root
        cmd = self.core.rig_cmd_root if kind == "cgcpf" else self.core.rig_cmd
        info = self._run_status(cmd("status.sh", kind=kind))
        info["_kind"] = kind
        return info

    def _read_status(self):
        kind = self._poll_kind()
        info = self._status_of(kind)
        # an image whose name doesn't say which rig runs it: a game may be up
        # on the other one (the app was restarted, or just started it)
        if (info.get("wsl") == "1" and info.get("running") != "1"
                and not self._busy):
            for other in self.core.kinds_to_try(self.file_path()):
                if other == kind or self.core.kind_of(self.file_path()):
                    continue
                more = self._status_of(other)
                if more.get("running") == "1":
                    self._kind, info = other, more
                    break
        # the app's own Linux, for the setup notice: on this worker, since a
        # cold answer costs wsl.exe calls (cached after that)
        try:
            info["_rt"] = runtime.status()[0]
        except Exception:                                  # noqa: BLE001
            pass
        return info

    def _footer_from_info(self):
        if self._last_up:
            self._footer_now("run", None, "Game running")
        else:
            self._footer_now("idle")

    def _title_note(self, name, info):
        """What to know about the running game, else about the picked one."""
        return self.core.note_for(name if info.get("running") == "1"
                                  else self.core.title_of(self.file_path()))

    def _apply(self, info):
        self._info = info
        was_up = self._last_up
        self._last_up = info.get("running") == "1"
        if was_up and not self._last_up:
            # the game ended (it quit, or was stopped elsewhere): so does its
            # window (while a save loads, the game is only being swapped)
            if not self._busy:
                self._started_here = False
                self._close_switches()
        up = self._last_up
        ready = up and info.get("attract") == "1"
        label, hint = self.core.state_text(info)
        tone = "ok" if ready else (
            "warn" if label in ("WSL not answering", "Docker not answering")
            else "")
        rss = int(info.get("rss_kb") or 0)
        secs = int(info.get("uptime_s") or 0)
        name = info.get("title_name") or (
            "Pulp Fiction (CGC)" if info.get("_kind") == "cgcpf" else "—")
        balls = "—"
        if up and info.get("balls"):
            try:
                tr, sh, play = (int(x) for x in info["balls"].split("/"))
                balls = "trough %d · lane %d · in play %d" % (tr, sh, play)
            except ValueError:
                pass
        values = {
            "title": name if up else "—",
            "balls": balls,
            "switches": (info.get("switches") or "—") if up else "—",
            "lamps": (info.get("leds_lit") or "—") if up else "—",
            "window": "—" if not up else
            "Not showing" if info.get("_window") is False else
            info["window"].replace("x", " × ") if info.get("window") else
            "On the desktop" if info.get("_window") else "—",
            "rss": (self.core.mem_text(rss) or "—") if up else "—",
            "uptime": ("%d:%02d" % (secs // 60, secs % 60)) if up and secs
            else "—",
        }
        msg, btn = self.core.setup_notice(info, info.get("_rt"),
                                   _runtime_ui.can_install())
        if msg:
            # the notice says it; the headline need not say it twice
            hint = "" if not up else hint
        kw = dict(state_label=label, state_hint=hint, tone=tone,
                  setup_msg=msg, setup_btn=btn,
                  cells=[{"label": lbl, "key": k, "value": values.get(k, "—")}
                         for lbl, k in self.CELLS],
                  note="" if self.core.can_run() else self.get("note"),
                  up=up, ready=ready, game=name if up else "",
                  slots_enabled=self._slots_ok(),
                  title_note=self._title_note(name, info))
        if self.core.can_run() and not kw["slots_enabled"]:
            kw["slots_sum"] = NO_STATES_MAC if self.core.in_box() else NO_STATES_PF
        if not self._busy:
            kw["go_label"] = "Stop" if up else "Start"
            kw["go_enabled"] = self.core.can_run()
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
        if rig_off() or not self.core.can_run():
            return
        if not self._started_here or not (self._last_up or self._busy):
            return
        try:
            subprocess.run(self.core.rig_cmd_root("stop.sh", kind=self._kind),
                           timeout=120,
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


TAB = EmulateCGCTab
