"""Plumbing the two web Emulate tabs of the JJP and Spike 1 rigs share.

The old Tk panels (the JJP and Spike 1 Emulate tabs) each carried the same
few pieces: log from any thread, the shared Volume / Mute control file, a
status poller that backs off while nothing runs, and a launch that streams
the rig's output line by line.  Here they are once, on the web UI's loop
instead of Tk's ``after``.

The rig facts themselves (how a rig script is invoked, how its status is
parsed, the control file's path) are NOT redefined here: they are imported
from the modules every rig shares (``webui/rig.py``,
``webui/emulate_core.py``), so no two tabs can disagree about them.

``PAD_UI_NO_RIG`` (set by the tests and the capture script) switches every
rig call off: no status poll, no launch, no WSL call of any kind.
"""

import os
import subprocess
import threading
import time

from pinball_decryptor.webui import rig as _rig
from . import emulate_core as _stern_emulate
from ..core import wsl_up as _wsl_up
from . import compat, wslg_windows
from .boot_show import BootShowMixin
from .emulate_playlog import PlayLogMixin
from .gamepad_card import GamepadCardMixin
from .see_over_game import OverGameMixin
from .tabs.base import rpc

#: The footer ladder the web window starts with (the Stern rig's); a JJP or
#: Spike 1 tab puts it back when its own manufacturer goes away, so the
#: Spike 2 tab never inherits another rig's slot names.
try:
    from .window import EMULATE_PHASES as DEFAULT_EMULATE_PHASES
except Exception:                                      # noqa: BLE001
    DEFAULT_EMULATE_PHASES = ("Copy card", "Boot", "Tech Alerts", "Attract")


def rig_off():
    """True when this session must not touch any emulator rig (tests and
    screen captures set ``PAD_UI_NO_RIG``)."""
    return os.environ.get("PAD_UI_NO_RIG", "") not in ("", "0")


def audio_ctl_file():
    return _stern_emulate.AUDIO_CTL_FILE


def load_audio_ctl():
    return _stern_emulate._load_audio_ctl()


def write_audio_ctl(gain, muted):
    return _stern_emulate._write_audio_ctl(gain, muted)


def windows_python(console=False):
    return _stern_emulate.windows_python(console=console)


def share_distro(distro):
    """The distro whose ``\\\\wsl.localhost`` share holds a rig's files:
    *distro* (the app's own Linux), or with none - a PC where the app's
    runtime is not in use, so the rig ran in the machine's DEFAULT distro -
    that distro's name.  None off Windows (the path is local there).

    The switch windows used to get the bare Linux path then, which Windows
    cannot open: the AP playfield window died at once with
    FileNotFoundError on every start (PAD-295)."""
    if distro:
        return distro
    try:
        from ..core import wsl_disk
        return wsl_disk.default_distro_name()
    except Exception:                                  # noqa: BLE001
        return None


class RigTabMixin(PlayLogMixin, BootShowMixin, OverGameMixin, GamepadCardMixin):
    """The shared half of the two services.  The host class is a
    :class:`~.tabs.base.TabService` and sets ``LOG_PREFIX``, ``PHASES``,
    ``POLL_*`` and implements ``_rig_ready()``, ``_read_status()`` and
    ``_apply(info)``."""

    POLL_MS = 2000
    POLL_IDLE_MS = 10000
    #: idle and off screen (PAD-1457): nothing shows the reading, and the
    #: app quit only stops a run this session started (which is "up" or
    #: busy, and keeps its pace), so an idle hidden tab stops polling and
    #: takes a fresh reading the moment it is shown (``_poll_on_show``)
    POLL_HIDDEN_MS = None
    POLL_FIRST_MS = 700
    LOG_PREFIX = ""
    PHASES = ()

    def _init_rig_state(self):
        self._poll_job = None
        self._poll_busy = False
        self._polled_once = False
        self._last_poll_at = 0.0
        self._stopped = False
        self._busy = False
        #: a Start or Stop is in flight (the Start button's spinner); a WSL
        #: restart only greys Start, as the Tk button was
        self._go_busy = False
        self._last_up = False
        #: this app pressed Start for the rig's run (or is starting it), so
        #: quitting stops it; a run it merely sees is somebody else's and is
        #: left alone (PAD-253)
        self._started_here = False
        self._info = {}
        self.set(window_note="", window_fixing=False)
        self._plog_init()                # PAD-2754: the Sound and video log
        self._see_init()                 # PAD-2289: See it in the game (see_over_game.py)
        self._vol_quiet = False
        vol0, mute0 = load_audio_ctl()
        self._volume_var = self.var("volume", "float", round(vol0 * 100, 1))
        self._mute_var = self.var("mute", "bool", bool(mute0))
        self._volume_var.trace_add("write", self._on_volume_change)
        self._mute_var.trace_add("write", self._on_volume_change)
        # Seed the control file now, so a first Start plays at what the
        # slider shows (the Tk panels did this in build()).  Not in a test
        # or capture session: those never touch the machine's files.
        if not rig_off():
            self._on_volume_change()

    # -- threads -> the loop ---------------------------------------------
    def _post(self, fn, *args):
        try:
            self.ctx.loop.post(fn, *args)
        except Exception:                              # noqa: BLE001
            pass

    def _after(self, ms, fn, *args):
        return self.ctx.loop.after(ms, fn, *args)

    def _popen(self, cmd, **kw):
        if rig_off():
            raise OSError("the emulator rig is switched off in this session")
        kw.setdefault("creationflags", _rig.CREATE_FLAGS)
        return subprocess.Popen(cmd, **kw)

    def _pad_rig(self):
        """(core module, rig, rig_cmd's own keywords) whose ctl.sh a controller plays through."""
        raise NotImplementedError

    def _pad_cmd(self):
        """tools/ap_emu/padstream.sh beside the running game, whichever rig that is."""
        core, name, kw = self._pad_rig()
        run = core.rig_cmd_root if getattr(self, "_boxed", False) else core.rig_cmd
        return run("../ap_emu/padstream.sh", name, **kw)

    def on_hide(self):
        self._pad_sync()

    # -- the Sound and video log (PAD-2754), at the points every tab passes --
    def _see_rig_starting(self):
        super()._see_rig_starting()
        self._plog_new_run()

    def _pad_sync(self):
        super()._pad_sync()
        self._plog_sync()

    def _pad_stop(self):
        super()._pad_stop()
        self._plog_stop()

    def _log(self, msg):
        """Log from ANY thread: the line is appended on the UI loop, in the
        order the workers produced them."""
        self._post(self.window.append_log, msg)

    def _footer(self, kind, pct=None, text=""):
        """Move the footer's ladder for THIS tab (the window ignores it while
        another tab shows, as the Tk window did)."""
        self._post(self._footer_now, kind, pct, text)

    def _footer_now(self, kind, pct=None, text=""):
        if self._boot_footer():          # a start on show has the footer
            return
        try:
            self.window.set_emulate_progress(kind, pct, text, tab=self.key)
        except Exception:                              # noqa: BLE001
            pass

    # -- volume ------------------------------------------------------------
    def _on_volume_change(self, *_args):
        """Volume / Mute moved: write the live control file every rig's
        player follows (shared with the other Emulate tabs)."""
        if self._vol_quiet:
            return
        try:
            gain = max(0.0, min(1.0, float(self._volume_var.get()) / 100.0))
        except (TypeError, ValueError):
            gain = 1.0
        write_audio_ctl(gain, bool(self._mute_var.get()))

    def _reload_volume(self):
        """Show what the control file says now: another Emulate tab may have
        moved the shared knob since this one was built."""
        vol, mute = load_audio_ctl()
        self._vol_quiet = True
        try:
            self._volume_var.set(round(vol * 100, 1))
            self._mute_var.set(bool(mute))
        finally:
            self._vol_quiet = False

    # -- the footer ladder -------------------------------------------------
    @property
    def BOOT_PHASES(self):
        return self.PHASES

    def _show_own_phases(self):
        self._show_phases()
        self._boot_footer()

    def _paint_footer(self):
        """The footer with no start on show: what the last status said."""
        self._footer_from_info()

    # -- the start as steps (PAD-2414; the steps are core/boot_steps.py's) --
    def _boot_line(self, line):
        """A line the start printed."""
        if self._boot_under_way() and self._boot.line(line):
            self._boot_paint()

    def _boot_paint(self):
        if self._boot_under_way():       # no status is read while it starts
            self.set(state_label=self._boot.words, state_hint="", tone="")
        super()._boot_paint()

    def _start_over(self, rc, why=""):
        """The start script ended with *rc* (None: it never ran), from its
        worker.  True when that is a good end; anything else is logged and
        marked on the step it stopped at, with *why* when the code says."""
        if rc == 0:
            self._post(self._boot_script_done)
            return True
        if rc is None:                   # _run_streaming logged the error
            why = why or "The emulator could not be started. The log says why."
        else:
            self._log("%sstart failed (exit %d). %s" % (self.LOG_PREFIX, rc, why))
        self._post(self._boot_fail, why or "The start stopped early. The log says why.")
        return False

    # -- the game's window on the Windows desktop (PAD-2646) ----------------
    def _window_title(self, _info):
        """What the game's window is called, as a pattern."""
        return wslg_windows.ANY

    def _window_shown(self, title=wslg_windows.ANY, secs=wslg_windows.WAIT_S):
        """Is the game's window there, given *secs* to come up?  From a
        worker.  None when that can't be asked, or the start was canceled."""
        if not wslg_windows.can_look():
            return None
        return wslg_windows.wait_shown(
            title, secs, stop=lambda: self._stopped or getattr(self, "_cancelling", False))

    def _tell_window(self, shown):
        """Put the warning with its Restart WSL button on the page, or take
        it off.  From a worker."""
        if shown is False:
            self._log(self.LOG_PREFIX + wslg_windows.NOT_SHOWN + " Press Restart WSL on this page, then press "
                      "Start again.")
        self._post(lambda: self.set(window_note=wslg_windows.NOT_SHOWN if shown is False else ""))

    @rpc
    def restart_wsl(self):
        """The warning's button: stop the game, then ``wsl --shutdown``."""
        if self._busy or self._refuse_off() or not compat.messagebox.askyesno("Restart WSL", wslg_windows.CONFIRM):
            return False
        self._busy = True
        self._started_here = False
        self._set_go(enabled=False)
        self.set(window_fixing=True)
        core, _name, kw = self._pad_rig()

        def work():
            try:
                subprocess.run(core.rig_cmd_root("stop.sh", **kw), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=120, creationflags=_rig.CREATE_FLAGS)
            except Exception as exc:                       # noqa: BLE001
                self._log("%sstop failed: %s" % (self.LOG_PREFIX, exc))
            ok = wslg_windows.shutdown_wsl(self._log, self.LOG_PREFIX, "restarting WSL…",
                                           "WSL was restarted. Press Start to run the game again.")
            self._post(lambda: self.set(window_fixing=False, **({"window_note": ""} if ok else {})))
            self._release()

        threading.Thread(target=work, daemon=True, name="pad-%s-wsl" % self.ns).start()
        return True

    def _start_broke(self, exc):
        """The start's own worker fell over."""
        self._log("%sstart failed: %s" % (self.LOG_PREFIX, exc))
        self._post(self._boot_fail, "The start stopped early: %s" % exc)

    def _boot_script_done(self):
        if self._boot_under_way() and not self._boot.WAITS:
            self._boot.ready()
            self._boot_paint()

    def _boot_status(self, info):
        """A status reading, before the tab applies it."""
        b = self._boot
        if b is None or not info or self._busy or b.failed:
            return
        if b.done:
            if not b.up(info):           # that game is over
                self._boot_clear()
            return
        was = b.page()
        b.status(info)
        if b.page() != was:
            self._boot_paint()

    def _restore_default_phases(self):
        f = self.store.get("shell", "footer") or {}
        mine = [tuple(self.PHASES)]
        if self._boot is not None:
            mine.append(tuple(s.label for s in self._boot.steps))
        if tuple(f.get("phases") or ()) in mine or \
                tuple(self.window._phases.get("emulate") or ()) in mine:
            try:
                self.window.set_emulate_phases(DEFAULT_EMULATE_PHASES)
            except Exception:                          # noqa: BLE001
                pass

    # -- polling -----------------------------------------------------------
    def _poll_wanted(self):
        """Poll whenever this machine has the rig.  The first reading comes
        at app start for every manufacturer; after that an idle tab polls
        only while it is on screen, and never wakes WSL to do it (PAD-1457:
        ``_run_status`` answers "WSL is not running" for a distro that is
        down).  A run this session started keeps its pace hidden or not, so
        the app quit still takes it down; a JJP key is handed to WSL when the
        JJP tab sees it, or at Start."""
        return not rig_off() and not self._stopped and self._rig_ready()

    def _start_polling(self):
        """The Tk panel's ``build()``: the first poll ``POLL_FIRST_MS`` after
        the tab is built."""
        self._pad_init()
        self._schedule_poll(self.POLL_FIRST_MS)

    def _poll_now(self):
        """A status reading now (and the schedule after it)."""
        self._cancel_poll()
        self._poll()
        self._schedule_poll()

    def _poll_on_show(self):
        """The tab came up: a reading older than one busy period is taken
        again at once, so Start / Stop never acts on a state up to
        ``POLL_IDLE_MS`` old (a second launch over a running game)."""
        self._pad_sync()
        if not self._poll_wanted():
            return
        if not self._busy and \
                time.monotonic() - self._last_poll_at > self.POLL_MS / 1000.0:
            self._poll_now()
        else:
            self._schedule_poll()

    def _schedule_poll(self, ms=None):
        if self._poll_job is not None or not self._poll_wanted():
            return
        if ms is None and not self._busy:
            ms = self._boot_poll_ms()    # a start on show is asked more often
        if ms is None:
            if not self._polled_once:
                ms = self.POLL_FIRST_MS
            elif self._last_up:
                ms = self.POLL_MS
            elif (not self._tab_visible() and not self._busy
                  and not getattr(self, "_started_here", False)):
                ms = self.POLL_HIDDEN_MS
            else:
                ms = self.POLL_IDLE_MS
        if ms is None:
            return
        try:
            self._poll_job = self.ctx.loop.after(ms, self._poll)
        except Exception:                              # noqa: BLE001
            self._poll_job = None

    def _cancel_poll(self):
        job, self._poll_job = self._poll_job, None
        if job is not None:
            try:
                self.ctx.loop.after_cancel(job)
            except Exception:                          # noqa: BLE001
                pass

    #: status checks in a row that got no answer in time while a game is up, before the game counts as gone
    SILENT_POLLS = 6
    _silent = 0
    _late = False           # the check under way ran out of time (_run_status)

    def _keeps_quiet(self, late):
        """PAD-2711: True when a check that ran out of time leaves the tab as it was: on a busy PC the rig can take
        longer to answer than the check waits, and no answer is not "the game ended"."""
        self._silent = self._silent + 1 if late else 0
        return bool(late and self._last_up and self._silent < self.SILENT_POLLS)

    def _poll(self):
        self._poll_job = None
        if not self._poll_wanted():
            return
        # Skipping rather than queueing: a status poll is a snapshot, and
        # the answer a stacked poll would give is the one already in flight.
        if self._poll_busy or self._busy:
            self._schedule_poll()
            return
        self._poll_busy = True

        def run():
            info = {}
            self._late = False
            try:
                info = self._read_status()
                if (info.get("running") == "1" and info.get("visible", "1") == "1"
                        and wslg_windows.can_look()):
                    info["_window"] = wslg_windows.shown(self._window_title(info))
            except _wsl_up.Asleep:
                # the rig's distro is down, so no game is up in it: said
                # without the status call that would have booted it
                info = _wsl_up.asleep_info()
            except Exception:                          # noqa: BLE001
                info = {}
            if self._stopped:
                self._poll_busy = False
                return

            def apply_and_release():
                self._poll_busy = False
                if self._keeps_quiet(self._late):
                    self._schedule_poll()
                    return
                self._polled_once = True
                self._last_poll_at = time.monotonic()
                try:
                    self._boot_status(info)
                    self._apply(info)
                    if self.get("window_note") and (not self._last_up or info.get("_window")):
                        self.set(window_note="")
                    self._pad_sync()
                finally:
                    # one bad reading must not end the polling for good
                    self._schedule_poll()

            self._post(apply_and_release)

        threading.Thread(target=run, daemon=True,
                         name="pad-%s-poll" % self.ns).start()

    def _tab_visible(self):
        """Is this tab the one on screen?"""
        try:
            return self.window.current_tab_key() == self.key
        except Exception:                              # noqa: BLE001
            return True

    def _run_status(self, cmd, timeout=25):
        """One status.sh round trip -> the parsed key=value dict.

        Raises :class:`wsl_up.Asleep` instead when the command would START
        WSL or its distro (PAD-1457): a status question never wakes it."""
        if _wsl_up.cmd_would_boot(cmd, known_up=self._last_up):
            raise _wsl_up.Asleep()
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=timeout,
                                 creationflags=_rig.CREATE_FLAGS)
            text = out.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            text, self._late = "", True
        except Exception:                              # noqa: BLE001
            text = ""
        return _rig.parse_status(text)

    # -- the launch --------------------------------------------------------
    def _run_streaming(self, cmd, timeout=1800, on_line=None):
        """Run a rig command, logging each line AS IT IS PRINTED (a launch
        captured and logged once at the end reads as a frozen app), bounded
        by ``timeout``.  ``on_line(line)`` sees every non-empty line.

        Returns the exit code, or None when the command could not start."""
        timed_out = {"v": False}
        if any(str(a).endswith("/watch.sh") for a in cmd):
            self._run_argv = list(cmd)          # PAD-2664: for the bot's extra games
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=1, universal_newlines=True,
                encoding="utf-8", errors="replace",
                creationflags=_rig.CREATE_FLAGS)
        except Exception as exc:                       # noqa: BLE001
            self._log("%scould not start the rig: %s" % (self.LOG_PREFIX,
                                                          exc))
            return None

        def _kill():
            timed_out["v"] = True
            try:
                proc.kill()
            except Exception:                          # noqa: BLE001
                pass

        killer = threading.Timer(timeout, _kill)
        killer.daemon = True
        killer.start()
        try:
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                self._log(self.LOG_PREFIX + line)
                self._post(self._boot_line, line)
                if on_line is not None:
                    try:
                        on_line(line)
                    except Exception:                  # noqa: BLE001
                        pass
        finally:
            killer.cancel()
            try:
                proc.stdout.close()
            except Exception:                          # noqa: BLE001
                pass
            proc.wait()
        if timed_out["v"]:
            self._log("%sstart timed out — the rig was stopped."
                      % self.LOG_PREFIX)
        return proc.returncode

    def _refuse_off(self):
        """True (and a log line) when the rig is switched off for this
        session: a test or a capture must never start anything."""
        if rig_off():
            self.log("%sthe emulator rig is switched off in this session "
                     "(PAD_UI_NO_RIG)." % self.LOG_PREFIX)
            return True
        return False
