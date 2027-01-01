"""Emulate BoF tab: run a Barrels of Fun game on this PC.

THIN, like the JJP tab: every step of the launch (decrypt, boards, game)
lives in ``tools/bof_emu/watch.sh``.  This service starts it (and cancels
it), stops it, and polls ``status.sh``.

The machine's switches are a WINDOW of their own, as the Stern and JJP rigs'
are: ``tools/bof_emu/bofpf.py``, the game's own playfield drawing with every
switch on it plus a labelled list, run on the app's Windows Python.  This tab
opens it once the game has found its boards, reopens it on request, and
closes it on Stop.

Exports ``bof_emulate_fun_var`` (the run logic persists it per project) and
answers ``emulate_shutdown`` (the app-quit fan-out).  ``launch_fun(path)``
starts a given build - the hook for "play what Write just built".
"""

import os
import subprocess
import sys
import tempfile
import threading

from pinball_decryptor.webui import rig as _rig
from .. import compat
from ...core import rigslot, timesync
from .. import emulate_bof_core as bof
from .. import macbox
from ...plugins.bof.boot_steps import BofBoot
from ..emulate_jjp_common import (RigTabMixin, rig_off, load_audio_ctl,
                                  windows_python)
from ..box_saves import BoxSavesMixin
from ..emulate_project import PlayProjectMixin
from ..emulate_replay_makers import BoFMachineReplayMixin
from .base import TabService, rpc
from .emulate import physical

#: PAD-1308: a cabinet's screens.  tools/spike2_emu/vpx/padsplit.py shows
#: each display of the game's one window on its own monitor (DWM thumbnails)
#: and the run keeps the window itself under one of them; its setting is
#: shared with the Visual Pinball kit.  A script beside the rig, loaded by
#: path like the Stern tab's padisplay.
_PADSPLIT = {}


def _on_windows():
    """The split is Windows' (DWM thumbnails of a WSLg window)."""
    return sys.platform == "win32"


def padsplit_path():
    return os.path.join(os.path.dirname(bof.rig_dir()), "spike2_emu", "vpx",
                        "padsplit.py")


def padsplit_mod():
    """The kit's padsplit module, or None when this install has none."""
    path = padsplit_path()
    if path not in _PADSPLIT:
        mod = None
        if os.path.isfile(path):
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("pad_padsplit", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            except Exception:                              # noqa: BLE001
                mod = None
        _PADSPLIT[path] = mod
    return _PADSPLIT[path]


SPLIT_TIP = ("For a cabinet with a screen per display: the game draws all its "
             "displays in one window, and each one is shown full screen on the "
             "monitor picked for it, above everything else. The game's own "
             "window hides under one of them. Applies when the game starts.")

#: the status bar's steps as the split's loading screens show them
SPLIT_BOOT = {"copy": 5, "boot": 65, "techalerts": 80}

INTRO = ("Run a Barrels of Fun game on this PC - Dune, Winchester Mystery "
         "House, Labyrinth or Bon Jovi. The game is a native Linux program, so it runs "
         "directly; the emulator stands in for the machine's boards.\n"
         "Pick the machine's .fun update file, or one the Write tab built, to "
         "play a mod before it goes on a USB stick.")

FUN_TIP = ("A Barrels of Fun update file (.fun). It is only read: the "
           "emulator unpacks a copy inside the app's Linux, and keeps the last "
           "two so the next start is instant.")

SOUND_TIP = ("Play the game's sound on this PC. Applies when the game starts; "
             "the game's own volume is in its service menu.")

SWITCHES_TIP = ("The machine's switches: the game's own playfield drawing with "
                "every switch on it, and a labeled list. Hold a switch with "
                "the mouse, right-click to latch it.")

#: The status grid (label, key into the values _apply computes).
CELLS = (
    ("Game", "title"),
    ("Boards", "boards"),
    ("Balls", "balls"),
    ("LEDs lit", "leds"),
    ("Drivers set up", "drivers"),
    ("Memory", "rss"),
    ("Uptime", "uptime"),
)


SPLIT_NOT_SAVED = ("Each display is on its own screen, and a game shown that way can't be "
                   "saved. Untick Show each display on its own screen, tick Allow save "
                   "states, then start the game again.")


class EmulateBoFTab(PlayProjectMixin, BoxSavesMixin, RigTabMixin, BoFMachineReplayMixin, TabService):
    ns = "emulate_bof"
    key = "Emulate BoF"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = ("bof_emulate_fun_var",)

    LOG_PREFIX = "BoF: "
    #: the Sound and video log (webui/emulate_playlog.py)
    PLAYLOG = "bof"
    PHASES = bof.PHASES
    POLL_MS = bof.POLL_MS
    POLL_IDLE_MS = bof.POLL_IDLE_MS
    POLL_FIRST_MS = bof.POLL_FIRST_MS

    # save states (webui/box_saves.py)
    SLOTS_LOG = "BoF"
    BOX_RIGS = "bof"
    PROJECT_KEEPS = True        # patching the whole game program takes a while
    #: Dune falls from 50-90 pictures a second to about 20 drawn by the processor
    SAVES_DEFAULT = False
    SAVES_LIVE_SOUND = False
    _box_core = bof

    def _run_saves_env(self, split_env):
        """Split screens win: padsplit.py shows parts of the game's own
        window, and a game that can be saved has none."""
        env = self._saves_env()
        if env and split_env:
            self._log("BoF: this run can't be saved, because each display is on its own screen.")
            return []
        return env

    def _cannot_save(self):
        return SPLIT_NOT_SAVED if self._split_proc else super()._cannot_save()

    def _slot_load(self, ref):
        if not self._busy:
            self._split_end()       # a loaded game has one window
        super()._slot_load(ref)

    def _slot_game(self, game):
        return bof.title_name(game)

    def __init__(self, window):
        super().__init__(window)
        self.bof_emulate_fun_var = self.var("fun")
        self._init_rig_state()
        #: a Start is in flight (the button is Cancel) / its cancel is
        self._starting = False
        self._cancelling = False
        #: the switch window (bofpf.py), when this app opened one
        self._sw_proc = None
        #: the split's process (padsplit.py) and the status file it reads
        self._split_proc = None
        self._split_status = None
        ok = bof.rig_available()
        if not ok:
            note = ("The Barrels of Fun emulator is missing from "
                    "tools/bof_emu - this install looks incomplete.")
        elif not bof.platform_ok():
            ok = False
            note = ("The Barrels of Fun emulator runs on Windows and on "
                    "a Mac. It does not run on a Linux computer.")
        else:
            note = ""
        self._init_box_saves()
        self._init_project(self.bof_emulate_fun_var)    # PAD-2770
        self._mr_init()     # PAD-2376: Replay a machine game (emulate_replay_makers.py)
        self.set(intro=INTRO, fun_tip=FUN_TIP, sound_tip=SOUND_TIP,
                 switches_tip=SWITCHES_TIP,
                 platform=sys.platform, rig_ok=ok,
                 go_label="Start", go_enabled=ok, busy=False, go_busy=False,
                 starting=False,
                 state_label="Checking…", state_hint="", tone="",
                 cells=[{"label": lbl, "key": k, "value": "—"}
                        for lbl, k in CELLS],
                 note=note, up=False, ready=False, game="", split_tip=SPLIT_TIP)
        self._split_paint()
        self._project_show()
        self._start_polling()

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def _rig_ready(self):
        return bof.rig_available()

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
        return bof, "bof", {}

    def on_close(self):
        self._stopped = True
        self._pad_stop()
        self._cancel_poll()

    def fun_path(self):
        """This tab's own .fun, else the one picked on Select card (the
        Extract input) - that page lists Emulate as working "straight from
        the card", so a card already picked must not be asked for again."""
        own = (self.bof_emulate_fun_var.get() or "").strip()
        if own:
            return own
        card = getattr(self.window, "extract_input_var", None)
        try:
            path = (card.get() or "").strip() if card is not None else ""
        except Exception:                                  # noqa: BLE001
            path = ""
        return path if path.lower().endswith(".fun") else ""

    # ------------------------------------------------------------------
    # the page's calls
    # ------------------------------------------------------------------
    @rpc
    def browse(self):
        path = self.window.ask_open(
            "bof_emulate_fun", "Select a Barrels of Fun .fun file",
            [("Barrels of Fun update", "*.fun"), ("All files", "*.*")],
            initialdir=self.window._initialdir_for(self.fun_path()))
        if path:
            self.bof_emulate_fun_var.set(os.path.normpath(path))
        return path or ""

    @rpc
    def toggle(self):
        """Start / Stop - and Cancel while a start is in flight (the button
        says so: unpacking a 4 GB build off a busy disk can take a long
        time, and nothing else could end it)."""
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
        """End the start in flight: tools/bof_emu/cancel.sh ends watch.sh and
        everything it started (the decrypt included), drops the half-unpacked
        build and stops any game that had come up."""
        if not self._starting or self._cancelling:
            return False
        self._cancelling = True
        self._project_cancel()
        self._set_go("Canceling…", False)
        self._log("BoF: canceling the start…")

        def work():
            try:
                out = subprocess.run(
                    bof.rig_cmd_root("cancel.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log("BoF: " + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log("BoF: cancel failed: %s" % exc)

        threading.Thread(target=work, daemon=True,
                         name="pad-bof-cancel").start()
        return True

    @rpc
    def switches(self):
        """Open (or bring back) the switch window for the running game."""
        if rig_off() or not self._last_up:
            return False
        info = dict(self._info)

        def work():
            self._open_switches(info)
        threading.Thread(target=work, daemon=True,
                         name="pad-bof-switches").start()
        return True

    def launch_fun(self, path, pad_dir=None):
        """Start the rig on *path* (a .fun), exactly as the Start button.  PAD-2156: *pad_dir*, the Modes tab's Try
        it folder (the mode runtime and its modes), is loaded into the game for this start only."""
        path = (path or "").strip()
        if not path or self._busy:
            return False
        self.bof_emulate_fun_var.set(path)
        self._start_async(pad_dir=pad_dir)
        return True

    # ------------------------------------------------------------------
    # the switch window
    # ------------------------------------------------------------------
    def _switch_window_cmd(self, info):
        """bofpf.py's command line for the running game, or None."""
        title = info.get("title")
        py = windows_python()
        if not title or not py:
            return None
        cmd = [py, os.path.join(bof.rig_dir(), "bofpf.py"), "--title", title,
               "--slot", info.get("slot") or "0"]
        distro = bof.rig_distro()
        if distro:
            cmd += ["--distro", distro]
            art = info.get("art") or ""
            if art.startswith("/"):
                # the picture lives in the app's Linux; Windows reads it
                # through the distro's share
                cmd += ["--art", "\\\\wsl.localhost\\%s%s"
                        % (distro, art.replace("/", "\\"))]
        return cmd

    def _box_window_cmd(self, info):
        """The same window on a Mac: opened in the container, beside the
        game.  None when no game is running."""
        title = (info or {}).get("title")
        if not title:
            return None
        args = ["--title", title, "--slot", info.get("slot") or "0"]
        if (info.get("art") or "").startswith("/"):
            args += ["--art", info["art"]]
        return bof.rig_cmd("playfield", *args)

    def _open_switches(self, info=None):
        if rigslot.hidden():
            # a session's app runs hidden: no window on the desktop, this
            # one included (PAD-309)
            self._log("BoF: a hidden run opens no playfield window "
                      "(PAD_HIDDEN=0 in this app's environment shows it).")
            return False
        if bof.in_box():
            if info is None or not info.get("title"):
                info = self._read_status()
            return macbox.open_screen(self._log, "BoF", "bof",
                                      self._box_window_cmd(info))
        if self._sw_proc is not None and self._sw_proc.poll() is None:
            return True              # already open (it keeps itself on top)
        if info is None or not info.get("title"):
            info = self._read_status()
        cmd = self._switch_window_cmd(info or {})
        if not cmd:
            self._log("BoF: could not open the switch window (no Python to "
                      "run it with, or the game is not running).")
            return False
        try:
            self._sw_proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=_rig.CREATE_FLAGS,
                env=self._window_env())
            return True
        except Exception as exc:                           # noqa: BLE001
            self._sw_proc = None
            self._log("BoF: could not open the switch window: %s" % exc)
            return False

    def _close_switches(self):
        """The window also closes itself once the game stops answering;
        this is the prompt version, for Stop and app quit."""
        proc, self._sw_proc = self._sw_proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:                              # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # PAD-1308: the cabinet's screens
    # ------------------------------------------------------------------
    def _split_paint(self):
        """The Cabinet screens card: the setting and the monitors now."""
        mod = padsplit_mod() if _on_windows() else None
        if mod is None:
            self.set(split=None)
            return
        try:
            s = mod.load()
            mons = physical(mod.padisplay.monitors)
        except Exception:                                  # noqa: BLE001
            self.set(split=None)
            return
        opts = [{"value": "0", "label": "Not shown"}] + [
            {"value": str(m["n"]),
             "label": "Monitor %d - %dx%d%s" % (m["n"], m["w"], m["h"],
                                                " (main)" if m["primary"] else "")}
            for m in mons]
        for part in mod.PARTS:
            n = s.get(part) or 0
            if n and not any(m["n"] == n for m in mons):
                opts.append({"value": str(n), "label": "Monitor %d - not connected" % n})
        self.set(split={"on": bool(s["on"]), "main": str(s.get("main") or 0),
                        "second": str(s.get("second") or 0), "fit": s["fit"],
                        "mons": opts})

    @rpc
    def split_set(self, key, value):
        """One change to the cabinet screens, saved at once; a game already
        running keeps its windows until it starts again."""
        mod = padsplit_mod()
        if mod is None:
            return False
        try:
            if key == "on":
                change = {"on": bool(value)}
            elif key in mod.PARTS:
                change = {key: max(0, int(value))}
            elif key == "fit" and value in ("keep", "fill"):
                change = {"fit": value}
            else:
                return False
            mod.save(change)
        except (OSError, TypeError, ValueError) as exc:
            self._log("BoF: cabinet screens not saved: %s" % exc)
            self._split_paint()
            return False
        self._split_paint()
        return True

    def _split_begin(self, fun):
        """Start the split for a run about to start, when it is on: its
        windows (a loading screen until the game is up) and watch.sh's
        environment for it.  [] when off, hidden, or not on Windows."""
        self._split_end()
        if not _on_windows() or rigslot.hidden():
            return []
        mod = padsplit_mod()
        py = windows_python()
        if mod is None or not py:
            return []
        try:
            setting = mod.load()
            if not mod.active(setting):
                return []
            env = physical(mod.place_env, setting)
        except Exception as exc:                           # noqa: BLE001
            self._log("BoF: cabinet screens off for this run: %s" % exc)
            return []
        title = ""
        try:
            from pinball_decryptor.plugins.bof.pipeline import detect_game
            title = detect_game(fun) or ""
        except Exception:                                  # noqa: BLE001
            pass
        tmp = tempfile.gettempdir()
        self._split_status = os.path.join(tmp, "pad_bof_split_%d.txt" % os.getpid())
        try:
            os.remove(self._split_status)
        except OSError:
            pass
        self._split_say("boot 0 Getting ready")
        try:
            self._split_proc = subprocess.Popen(
                [py, padsplit_path(), "--title", title, "--status", self._split_status,
                 "--parent", str(os.getpid()), "--focus", "last",
                 "--log", os.path.join(tmp, "padsplit.log")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=_rig.CREATE_FLAGS)
        except Exception as exc:                           # noqa: BLE001
            self._log("BoF: could not open the cabinet screens: %s" % exc)
            self._split_proc = None
            return []
        self._log("BoF: the game's displays go to their cabinet screens (%s)."
                  % " ".join(env))
        return env

    def _split_say(self, line):
        """A line for the split's status file (its last line is the state)."""
        if not self._split_status:
            return
        try:
            with open(self._split_status, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def _split_end(self):
        """The split ends with the run: told to stop (it closes its windows),
        and ended outright if it has not within two seconds."""
        proc, self._split_proc = self._split_proc, None
        if proc is not None:
            self._split_say("stop")

            def reap():
                try:
                    proc.wait(timeout=2)
                except Exception:                          # noqa: BLE001
                    try:
                        proc.terminate()
                    except Exception:                      # noqa: BLE001
                        pass
            threading.Thread(target=reap, daemon=True, name="pad-bof-split-end").start()
        self._split_status = None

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

    def _start_async(self, pad_dir=None):
        if self._refuse_off():
            return
        job = None if pad_dir else self._project_job()      # PAD-2770: the open project's changes over its original
        if job is False:
            return
        fun = job.original if job else self.fun_path()
        if not fun:
            compat.messagebox.showinfo(
                "Emulate",
                "Pick a Barrels of Fun .fun file first - the machine's own "
                "update file, or one the Write tab built.")
            return
        if not os.path.isfile(fun):
            compat.messagebox.showinfo("Emulate", "There is no file at\n%s"
                                       % fun)
            return
        self._busy = True
        self._see_rig_starting()         # PAD-2289: whose run this is
        # No spinner on the button while starting: it is the Cancel button
        # now, and the footer ladder shows the progress.
        self._go_busy = False
        self._starting = True
        self._cancelling = False
        self._started_here = True
        self._boot_begin(BofBoot)
        self._set_go("Cancel", True)
        _vol, muted = load_audio_ctl()
        split_env = self._split_begin(fun)
        saves_env = self._run_saves_env(split_env)
        if pad_dir:                                   # PAD-2156: custom modes (run_game.sh BOF_PAD_OVERLAY)
            split_env = split_env + ["BOF_PAD_OVERLAY=" + _rig.wsl_path(pad_dir)]

        def work():
            try:
                self._log("BoF: starting %s (a first start unpacks the build "
                          "- a minute or two; the next is instant)."
                          % os.path.basename(fun))
                if bof.in_box():
                    self._log("BoF: " + macbox.FIRST_START)
                timesync.quiet_clocks_async(self._log)   # PAD-1307: the clock
                project = self._project_env(job)
                if project is None:
                    if self._cancelling:
                        self._split_end()
                    else:
                        self._split_say("failed the project could not be prepared")
                    self._project_stopped()
                    return
                rc = self._run_streaming(
                    bof.rig_cmd_root(
                        "watch.sh", _rig.wsl_path(fun),
                        env=["BOF_KEYS=" + bof.title_keys(),
                             "PAD_VISIBLE=1",
                             "PAD_AUDIO=%d" % (0 if muted else 1)]
                        + split_env + saves_env + project + self._plog_env()
                        + rigslot.board_env() + rigslot.quiet_env()),
                    timeout=1800, on_line=self._split_line)
                if self._cancelling:
                    self._started_here = False
                    self._log("BoF: start canceled.")
                    self._post(self._boot_clear)
                    self._split_end()
                elif not self._start_over(rc, bof.EXIT_TEXT.get(rc, "")):
                    # it shows why for a few seconds, then closes itself
                    self._split_say("failed " + (bof.EXIT_TEXT.get(rc) or "exit %s" % rc))
                    self._split_proc = None
                    self._split_status = None
                else:
                    self._split_say("up")
                    self._open_switches()
                    self._tell_window(self._window_shown())
            except Exception as exc:                       # noqa: BLE001
                self._start_broke(exc)
                self._split_say("failed %s" % exc)
            finally:
                self._project_end(job)
                self._release()

        threading.Thread(target=work, daemon=True, name="pad-bof-start").start()

    def _split_line(self, line):
        """A line of the start, for the picture the split displays show."""
        for head, kind, text in bof.SPLIT_STEPS:
            if line.startswith(head):
                if kind in SPLIT_BOOT:
                    self._split_say("boot %d %s" % (SPLIT_BOOT[kind], text))
                return
        if line.startswith("progress "):
            try:
                pct = int(line.split()[1])
            except (IndexError, ValueError):
                return
            self._split_say("boot %d Decrypting the game… %d%%"
                            % (5 + pct * 55 // 100, pct))

    def _stop_async(self):
        if self._refuse_off():
            return
        self._busy = True
        self._go_busy = True
        self._started_here = False
        self._set_go("Stopping…", False)
        self._boot_clear()
        self._close_switches()
        self._split_end()

        def work():
            try:
                out = subprocess.run(
                    bof.rig_cmd_root("stop.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                self._log("BoF: " + out.stdout.decode("utf-8", "replace")
                          .strip())
            except Exception as exc:                       # noqa: BLE001
                self._log("BoF: stop failed: %s" % exc)
            finally:
                self._release()

        threading.Thread(target=work, daemon=True, name="pad-bof-stop").start()

    def _release(self):
        def done():
            self._busy = False
            self._go_busy = False
            self._starting = False
            self._cancelling = False
            self._set_go(enabled=bof.rig_available())
            self._poll_now()
        self._post(done)

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def _read_status(self):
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
            self._started_here = False
        hw = bof.hw_state(info)
        ready = bool((hw.get("status") or {}).get("hardware_connected"))
        label, hint = bof.state_text(info)
        tone = "ok" if self._last_up and ready else (
            "warn" if label in ("WSL not answering", "Docker not answering")
            else "")
        title = info.get("title") if self._last_up else ""
        rss = int(info.get("rss_kb") or 0)
        up = int(info.get("uptime_s") or 0)
        values = {
            "title": bof.title_name(title) if title else "—",
            "boards": bof.boards_text(hw) if self._last_up else "—",
            "balls": bof.balls_text(hw) if self._last_up else "—",
            "leds": str(hw.get("leds_lit", "—")) if self._last_up else "—",
            "drivers": str(hw.get("drivers_configured", "—"))
            if self._last_up else "—",
            "rss": ("%.1f GB" % (rss / 1048576.0)) if rss else "—",
            "uptime": ("%d:%02d" % (up // 60, up % 60)) if up else "—",
        }
        kw = dict(state_label=label, state_hint=hint, tone=tone,
                  cells=[{"label": lbl, "key": k, "value": values.get(k, "—")}
                         for lbl, k in CELLS],
                  note="" if bof.rig_available() else self.get("note"),
                  up=self._last_up, ready=ready,
                  game=bof.title_name(title) if title else "")
        if not self._busy:
            kw["go_label"] = "Stop" if self._last_up else "Start"
            kw["go_enabled"] = bof.rig_available()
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
        self._close_switches()
        self._split_end()
        if rig_off() or not bof.rig_available() or not bof.platform_ok():
            return
        if not self._started_here or not (self._last_up or self._busy):
            return
        try:
            subprocess.run(bof.rig_cmd_root("stop.sh"), timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_rig.CREATE_FLAGS)
        except Exception:                                  # noqa: BLE001
            pass

    shutdown_sync = emulate_shutdown


TAB = EmulateBoFTab
