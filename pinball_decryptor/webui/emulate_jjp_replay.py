"""The Emulate JJP tab's Replay a machine game card (PAD-1805; Spike 2's is emulate_replay.py, PAD-1786).

Pick the zip Grab logs (Network tab) brought back from a Jersey Jack machine, pick one of the games in it, and the
game is played again on the JJP rig: the stock ISO the machine runs, the machine's settings (/jjpe/perm), PAD's
mode runtime with the title's mode folder, and every switch fed at the time the machine saw it
(core/machine_replay.build_jjp_recording makes the recording; tools/jjp_emu/jjpreplayrun.sh boots it and
jjpreplay.py feeds it). The game runs on the replay's clock (tools/replay/padspeed.c, PAD-2376), so the card sets
the speed, pauses and jumps on as on the other makers' tabs.
When it ends the card shows the machine's mode log beside the replay's and where the two part.

The rig is one game at a time: the replay takes it as the Start button would (Start stays greyed meanwhile) and
puts the rig's own settings back after.

State: the ``mreplay`` key of the ``emulate_jjp`` namespace, one dict.
"""
import json
import os
import subprocess
import tempfile
import threading
import time

from ..core import machine_replay as MRP
from ..core import rigslot
from ..plugins.jjp import custom_modes as CM
from . import emulate_jjp_core as jjp
from . import rig as _rig
from .emulate_clip import ClipMixin
from .emulate_replay import SHOW_LINES, SPEEDS, report, wrong_maker
from .tabs.base import rpc

#: how often the card reads the replay's state file, s
POLL_S = 0.5
#: the longest a replay may run, boot included, s
RUN_TIMEOUT_S = 4 * 3600

#: jjpreplay.py's phases, in words for the card
PHASES = {"waiting": "Booting the game; the replay starts once it is in attract.",
          "settling": "In attract. Letting the game finish starting up.",
          "feeding": "Replaying the machine's switches.",
          "game over wait": "All switches fed. Waiting for the game to end.",
          "done": "Done.",
          "done (no game over)": "Done, but the game did not end where the machine's did.",
          "stopped": "Stopped.",
          "no attract": "The game never reached attract mode on the rig."}
#: jjpreplayrun.sh's exit codes, in words
ENDS = {2: "The recording could not be read.",
        3: "The game did not start on the rig. Its log is in the replay's folder.",
        4: "The game never reached attract mode on the rig.",
        5: "Stopped."}


def replay_dir():
    """Where recordings and replay output go: the temp dir, under a ``jjp_`` name of its own."""
    return os.path.join(tempfile.gettempdir(), "jjp_machine_replay")


def iso_folders(iso=""):
    """The folders searched for the stock ISO: the tab's own ISO's folder, then PAD's image library."""
    out = []
    if iso:
        out.append(os.path.dirname(iso))
    for d in (os.path.join("D:" + os.sep, "Pinball", "images", "JJP"),):
        if d not in out:
            out.append(d)
    return out


def mode_folder(iso):
    """The person's mode folder for the title of *iso* (its stem, as the Modes tab names it), or "" when none."""
    label = os.path.splitext(os.path.basename(iso))[0]
    d = CM.title_dir(label, seed=False)
    return d if os.path.isdir(d) else ""


def jjp_report(rec, out):
    """The divergence check of a finished JJP replay (jjpreplayrun.sh's out folder)."""
    return report(rec, out, trace_name="pad_input_trace.log", mode_name="jjpmodes.log", convert=MRP.jjp_mode_log)


class JJPReplayMixin(ClipMixin):
    """The card's RPCs on the Emulate JJP tab. Needs its ``set``, ``window``, ``_post``, ``_log``, ``_busy``,
    ``_last_up``, ``iso_path``, ``_attach_dongle``, ``_set_go`` and ``_release``."""

    #: Guns N' Roses takes 60 ms for a picture at any speed, and is filmed at normal speed then (PAD-2803)
    _CLIP_PACE = 1.3

    def _mr_init(self):
        self._mr = dict(zip="", games=[], sel=None, why="", isos=[], iso="", run=None, report=None, busy=False)
        self._mr_logs = None
        self._mr_proc = None
        self._mr_paths = None
        self._mr_stop = False
        self._clip_init()
        self._mr_push()

    def _mr_push(self, **kw):
        self._mr.update(kw)
        self.set(mreplay=dict(self._mr, speeds=list(SPEEDS)))

    # ---- the zip and the game ---------------------------------------------------------------
    @rpc
    def mreplay_pick(self):
        path = self.window.ask_open("emulate_machine_logs", "Pick the logs zip from the machine",
                                    [("Logs zip", "*.zip"), ("All files", "*.*")])
        if not path:
            return ""
        path = os.path.normpath(path)
        self._mr_push(zip=path, games=[], sel=None, clip=None, why="Reading the logs…", isos=[], iso="", report=None,
                      busy=True)

        def work():
            try:
                logs = MRP.read_logs(path)
                why = MRP.why_no_games(logs)
            except MRP.ReplayError as e:
                logs, why = None, str(e)
            self._post(self._mr_read, path, logs, why)
        threading.Thread(target=work, daemon=True, name="pad-jjp-mreplay-read").start()
        return path

    def _mr_read(self, path, logs, why):
        if path != self._mr["zip"]:
            return
        other = wrong_maker(logs, "jjp") if logs is not None else ""
        if other:
            logs, why = None, other
        self._mr_logs = logs
        games = [dict(i=g.index, label=g.label()) for g in (logs.games if logs else [])]
        self._mr_push(games=games, why=why, busy=False)
        if games:
            self.mreplay_select(games[-1]["i"])        # the latest game: most often the one asked about

    def _mr_game(self):
        logs, sel = self._mr_logs, self._mr["sel"]
        if logs is None or sel is None:
            return None
        return next((g for g in logs.games if g.index == sel), None)

    @rpc
    def mreplay_select(self, index):
        self._mr["sel"] = int(index)
        g = self._mr_game()
        if g is None:
            return False
        self._clip_offer(g)
        isos = MRP.jjp_iso_candidates(self._mr_logs, g, iso_folders(self.iso_path()))
        why = "" if isos else ("Pick the %s %s ISO under Game ISO first. The replay runs the game the machine ran."
                               % (g.title, g.version))
        if MRP.old_jjp_runtime(self._mr_logs.mode_log, g):       # PAD-1829: say before the run, not only after it
            why = (why + " " + MRP.OLD_RUNTIME_NOTE).strip()
        self._mr_push(isos=isos, iso=isos[0] if isos else "", why=why)
        return True

    @rpc
    def mreplay_iso(self, path):
        if path in self._mr["isos"]:
            self._mr_push(iso=path)

    # ---- the run ----------------------------------------------------------------------------
    def _mr_running(self):
        return self._mr["run"] is not None and self._mr["run"].get("state") in ("starting", "running")

    @rpc
    def mreplay_start(self):
        return False if self._clip_busy() else self._mr_begin()

    @staticmethod
    def _clip_name(g):
        return CM.GAME_NAMES.get(g.title, g.title)

    def _clip_begin(self, cut):
        return self._mr_begin()

    def _clip_halt(self):
        self._mr_stop = True
        self._mr_ctl("stop")

    def _mr_begin(self):
        g = self._mr_game()
        iso = self._mr["iso"]
        if g is None or not iso or self._mr_running():
            return False
        from . import multiboot_docker as D
        # parity: a Mac's container has no USB, so no security key, and none of the game's Linux devices
        if D.enabled():
            self._mr_push(why="Jersey Jack games do not run in the app on a Mac, and the replay records its own "
                              "game. Use the app on Windows or Linux for this.")
            return False
        if self._busy or self._last_up:
            self._mr_push(why="Stop the game on the rig first. The replay needs the rig to itself.")
            return False
        base = os.path.join(replay_dir(), time.strftime("%Y%m%d-%H%M%S"))
        paths = dict(rec=os.path.join(base, "rec"), out=os.path.join(base, "out"))
        paths.update(ctl=os.path.join(paths["out"], "ctl"), state=os.path.join(paths["out"], "state.json"),
                     start_ms=g.start_ms)
        self._mr_paths = paths
        self._mr_stop = False
        self._busy = True
        self._set_go("Replaying…", False)
        self._mr_push(report=None, why="", run=dict(state="starting", line="Getting the mode runtime ready…",
                                                    at=0, length=max(1, (g.end_ms - g.start_ms) // 1000), fed=0,
                                                    total=g.edges, speed=1.0, paused=False))
        threading.Thread(target=self._mr_work, args=(g, iso, paths), daemon=True, name="pad-jjp-mreplay").start()
        return True

    def _mr_line(self, words, **kw):
        run = dict(self._mr["run"] or {}, line=words, **kw)
        self._post(lambda: self._mr_push(run=run))

    def _mr_runtime(self, iso):
        """The mode runtime for *iso*, built once (as the Modes tab's Try it does); "" when it would not build."""
        runtime = CM.runtime_path(iso)
        if os.path.isfile(runtime):
            return runtime
        from . import multiboot_core as MC
        self._mr_line("Building the mode runtime for %s (once for this ISO)…" % os.path.basename(iso))
        os.makedirs(os.path.dirname(runtime), exist_ok=True)
        argv = MC.root_command(CM.runtime_args(iso, runtime, MC.wsl))
        if callable(argv):
            argv = argv([])
        out = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1800,
                             creationflags=_rig.CREATE_FLAGS)
        if out.returncode != 0 or not os.path.isfile(runtime):
            tail = out.stdout.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
            self._log("JJP replay: the mode runtime did not build: %s" % tail[0])
            return ""
        return runtime

    def _mr_work(self, g, iso, paths):
        rc, why = None, ""
        try:
            runtime = self._mr_runtime(iso)
            if not runtime:
                why = "The mode runtime did not build, so the replay cannot record its own game. The log says why."
                return
            os.makedirs(paths["out"], exist_ok=True)
            folder = mode_folder(iso)
            MRP.build_jjp_recording(self._mr_logs, g, paths["rec"], _rig.wsl_path(iso),
                                    modes=(_rig.wsl_path(runtime), _rig.wsl_path(folder) if folder else ""))
            if self._mr_stop or self._clip_cancel.is_set():
                rc = 5
                return
            self._mr_line("Attaching the security key…")
            if not self._attach_dongle():
                why = "The security key is not in WSL, so the game cannot start. Plug it in and try again."
                return
            self._mr_line("Booting the game with the machine's settings…")
            proc = self._mr_popen(paths)
            self._mr_proc = proc
            threading.Thread(target=self._mr_drain, args=(proc,), daemon=True).start()
            t0 = time.monotonic()
            while proc.poll() is None:
                # the runner clears its ctl file as it starts: a Stop pressed during the boot is said again
                if self._mr_stop or time.monotonic() - t0 > RUN_TIMEOUT_S:
                    self._mr_ctl("stop")
                self._mr_poll(paths)
                time.sleep(POLL_S)
            self._mr_poll(paths)
            rc = proc.returncode
        except (OSError, ValueError, subprocess.SubprocessError, MRP.ReplayError) as e:
            why = "The replay could not run: %s" % e
        finally:
            self._mr_proc = None
            self._post(self._mr_ended, rc, why, paths)

    def _mr_popen(self, paths):
        """jjpreplayrun.sh as root on the rig, its output piped."""
        cmd = jjp.rig_cmd_root("jjpreplayrun.sh", _rig.wsl_path(paths["rec"]), _rig.wsl_path(paths["out"]),
                               *(["--clip", self._clip_arg()] if self._clip_arg() else []),
                               env=["PAD_LABEL=PAD-replay"] + rigslot.board_env() + rigslot.quiet_env())
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=_rig.CREATE_FLAGS)

    def _mr_drain(self, proc):
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self._log("JJP replay: " + line)
            if "making the video again at normal speed" in line:
                self._post(self._clip_again)

    def _mr_poll(self, paths):
        try:
            with open(paths["state"], encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            return
        kw = dict(at=int(st.get("at_s", 0)), fed=st.get("fed", 0), total=st.get("edges", 0),
                  speed=st.get("speed", 1.0), paused=bool(st.get("paused")))
        phase = st.get("phase", "")
        if phase == "feeding":
            kw["state"] = "running"
        self._mr_line(PHASES.get(phase, phase or "Starting…"), **kw)
        if phase == "feeding":
            at = st["at"] - paths["start_ms"] if "at" in st else float(st.get("at_s", 0)) * 1000
            self._post(lambda: self._clip_at(at, st))

    def _mr_ended(self, rc, why, paths):
        self._busy = False
        self._release()
        run = dict(self._mr["run"] or {})
        ok = rc == 0
        run["state"] = "done" if ok else "failed"
        if why:
            run["line"] = why
        elif rc is not None and rc != 0:
            run["line"] = ENDS.get(rc, "The replay ended early (code %s). Its log is in %s." % (rc, paths["out"]))
        if self._clip_arg():                                 # PAD-2469: this one was for a video
            self._mr_push(run=None)
            self._clip_replayed(ok, paths["out"], run["line"])
            return
        self._mr_push(run=run)
        if rc not in (0, 5) and not os.path.isfile(os.path.join(paths["out"], "pad_input_trace.log")):
            return

        def check():
            try:
                rep = jjp_report(paths["rec"], paths["out"])
                rep["machine"] = rep["machine"][:SHOW_LINES]
                rep["replay"] = rep["replay"][:SHOW_LINES]
            except (OSError, ValueError, MRP.ReplayError) as e:
                rep = dict(text="The two games could not be compared: %s" % e, machine=[], replay=[], scores=[])
            self._post(lambda: self._mr_push(report=rep))
        threading.Thread(target=check, daemon=True, name="pad-jjp-mreplay-check").start()

    def _mr_ctl(self, line):
        if not self._mr_paths:
            return False
        os.makedirs(self._mr_paths["out"], exist_ok=True)
        with open(self._mr_paths["ctl"], "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        return True

    @rpc
    def mreplay_speed(self, k):
        k = float(k)
        return k in SPEEDS and self._mr_running() and self._mr_ctl("speed %g" % k)

    @rpc
    def mreplay_pause(self):
        run = self._mr["run"] or {}
        return self._mr_running() and self._mr_ctl("resume" if run.get("paused") else "pause")

    @rpc
    def mreplay_jump(self, seconds):
        try:
            s = float(seconds)
        except (TypeError, ValueError):
            return False
        return self._mr_running() and self._mr_ctl("jump %d" % (self._mr_paths["start_ms"] + int(s * 1000)))

    @rpc
    def mreplay_stop(self):
        if not self._mr_running():
            return False
        self._mr_stop = True
        return self._mr_ctl("stop")

    @rpc
    def mreplay_open_folder(self):
        if self._mr_paths and os.path.isdir(self._mr_paths["out"]) and hasattr(os, "startfile"):
            os.startfile(os.path.dirname(self._mr_paths["out"]))     # noqa: S606 - the user's own folder
            return True
        return False
