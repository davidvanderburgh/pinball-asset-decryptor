"""The Emulate tab's Replay a machine game card (PAD-1786).

Pick the zip Grab logs (Network tab) brought back from the machine, pick one of the games in it, and the game is
played again on a rig of its own: the card it ran, the machine's settings, PAD's mode runtime and modes, and every
switch fed at the game time it happened (core/machine_replay.py makes the recording; tools/spike2_emu/replayrun.sh
boots it and swreplay.py feeds it). While it runs the card sets the speed, pauses, jumps on and stops, and shows the
machine's mode log beside the replay's as the game goes (PAD-1807: swreplay.py copies the rig's log out as
mode.live.log); when it ends, the full check of the two and where they part.

PAD-1804: a game played on a Spike 3 machine (its trace maps its switches, machine_replay.platform_of) goes to the
Spike 3 rig instead: tools/spike3_emu/s3replay.sh boots it and s3replay.py feeds it, with the same step lines,
control file and state file. PAD-2151: the game's clock there runs at the replay's speed (s3speed.so), so the card
offers the same speeds and jump as for a Spike 2 game.

The Emulate Spooky tab has the same card (PAD-1806, :class:`SpookyMachineReplayMixin`): the logs are the pad_logs
folder PAD's Spooky runtime puts on the machine's USB stick, and the replay boots the update the machine ran
(tools/spooky_emu/spkreplayrun.sh, spkreplay.py).

PAD-2376: American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers have it too
(emulate_replay_makers.py, on tools/replay/replayrun.sh). Every maker's replay runs on the replay's clock
(tools/replay/padspeed.c), so every card has the speeds, Pause and Jump.

State: the ``mreplay`` key of the tab's namespace, one dict.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from ..core import machine_replay as MRP
from ..plugins.stern import mode_runtime as MRT
from ..plugins.stern import mode_tryit as MT
from .emulate_clip import ClipMixin
from .tabs.base import rpc

#: the speeds the card offers
SPEEDS = (0.5, 1.0, 2.0, 4.0)
#: PAD-1804: a game played on a Spike 3 machine is replayed by the Spike 3 rig's script, beside the Spike 2 rig's
S3_REPLAY = "../spike3_emu/s3replay.sh"
#: lines of each mode log the card shows at most
SHOW_LINES = 400
#: how often the card reads the replay's state file, ms
POLL_MS = 500


def replay_dir():
    """Where recordings and replay output go: the temp dir, under a ``spike2_`` name the scratch clean-up knows."""
    return os.path.join(tempfile.gettempdir(), "spike2_machine_replay")


def _wsl(path):
    return MT._wsl_path(path)


def port_title_version(path):
    """``(title, version)`` from a port's first line (``# godzilla_le 1.16 - ...``), or None."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            line = f.readline()
    except OSError:
        return None
    mm = re.match(r"#\s*(\S+)\s+(\S+)", line)
    return (mm.group(1), mm.group(2)) if mm else None


def _object_arch(path):
    """``"a64"`` for a 64-bit mode object (Spike 3's), else ``"arm"``."""
    try:
        with open(path, "rb") as f:
            return "a64" if f.read(5)[4:5] == b"\x02" else "arm"
    except OSError:
        return "arm"


def modes_stage(game, dest, tryit_stage=None):
    """A stage of modes for the replay of *game* in *dest*: ``(dest, what)``, *what* a sentence for the card.

    The Modes tab's last Try it stage when it is for this title and version (the modes themselves, so their log
    can be compared); else PAD's mode runtime and the game's port alone, which still record the replay's switches
    and scores. ``(None, why)`` when there is no port for the build (no mode can run on it)."""
    from ..plugins.stern.mode_project import version_key
    # parity: dispatch, a Spike 3 game runs 64-bit modes, Spike 2 runs 32-bit ones
    arch = "a64" if MRP.platform_of(game) == "spike3" else "arm"     # PAD-1804: a Spike 3 game, 64-bit modes
    tryit_stage = tryit_stage or MT.stage_dir()
    port = os.path.join(tryit_stage, MT.PORT_NAME)
    tv = port_title_version(port)
    obj = os.path.join(tryit_stage, MT.OBJECT_NAME)
    if (tv and tv[0] == game.title and version_key(tv[1]) == version_key(game.version)
            and os.path.isfile(obj) and _object_arch(obj) == arch):
        shutil.copytree(tryit_stage, dest, dirs_exist_ok=True)
        return dest, "Runs the modes from your last Try it on the Modes tab."
    port = MRT.port_file(game.title, game.version, arch=arch)
    try:
        obj = MRT.prebuilt_object(arch)
    except FileNotFoundError:
        obj = None
    if not port or not obj or not os.path.isfile(obj):
        return None, ("PAD's modes cannot run on %s %s yet, so the replay can feed the switches but cannot record "
                      "its own game to compare." % (game.title, game.version))
    os.makedirs(dest, exist_ok=True)
    shutil.copy2(obj, os.path.join(dest, MT.OBJECT_NAME))
    shutil.copy2(port, os.path.join(dest, MT.PORT_NAME))
    return dest, ("Runs PAD's mode runtime without your modes. Use Try it on the Modes tab first to compare the "
                  "modes too.")


class LiveLog:
    """The replay rig's mode log as swreplay.py copies it out (mode.live.log), read on from where the last read
    stopped: the lines of the latest boot, as ``[(ms, tag, text)]`` (PAD-1807)."""

    def __init__(self, path):
        self.path, self.pos, self.lines = path, 0, []

    def read(self):
        """Read what is new; True when there was."""
        try:
            size = os.path.getsize(self.path)
            if size < self.pos:                       # copied again from the start: a new log
                self.pos, self.lines = 0, []
            if size == self.pos:
                return False
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read(size - self.pos)
        except OSError:
            return False
        data = data[:data.rfind(b"\n") + 1]
        self.pos += len(data)
        for line in data.decode("utf-8", "replace").splitlines():
            mm = MRP.LOGLINE.match(line)
            if not mm:
                continue
            ms = int(mm.group(1))
            if self.lines and ms < self.lines[-1][0]:  # the clock went back: a new boot
                self.lines = []
            self.lines.append((ms, mm.group(2), mm.group(3)))
        return bool(data)


def live_view(machine_part, start_ms, log, st):
    """The card's live view of a running replay: :func:`machine_replay.live` of the machine's lines and the
    replay's (*log*, a :class:`LiveLog`) at swreplay's state *st*, the newest SHOW_LINES of each. None before
    swreplay says how its clock lines up."""
    if not st or "shift" not in st:
        return None
    at = int(st.get("at", 0)) - start_ms
    v = MRP.live(machine_part, start_ms, log.lines, start_ms + int(st["shift"]), at)
    for side, key in (("machine", "machine_index"), ("replay", "replay_index")):
        cut = max(0, len(v[side]) - SHOW_LINES)
        v[side] = v[side][cut:]
        if v["parted"]:
            v["parted"][key] -= cut
    return dict(text=v["text"], machine=v["machine"], replay=v["replay"], parted=v["parted"])


def read_log_entries(path):
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                mm = MRP.LOGLINE.match(line)
                if mm:
                    out.append((int(mm.group(1)), mm.group(2), mm.group(3)))
    except OSError:
        pass
    return out


def report(rec, out, trace_name="pad_input_trace", mode_name="mode.log", convert=None):
    """The divergence check of a finished replay: the recording folder *rec* and replayrun.sh's --out *out*.

    PAD-1805: a JJP replay's out folder names them ``pad_input_trace.log`` and ``jjpmodes.log``, the latter in
    the runtime's own form (*convert*: ``machine_replay.jjp_mode_log``)."""
    with open(os.path.join(rec, "run.json"), encoding="utf-8") as f:
        info = json.load(f)
    with open(os.path.join(rec, "switches.log"), encoding="utf-8", errors="replace") as f:
        mine = MRP.games_in(f.read())
    if not mine:
        raise MRP.ReplayError("The recording has no game in it.")
    try:
        with open(os.path.join(out, trace_name), encoding="utf-8", errors="replace") as f:
            theirs = MRP.games_in(f.read())
    except OSError:
        theirs = []
    rgame = theirs[0] if theirs else None
    rpart = []
    if rgame and rgame.runtime:
        rpart = MRP.mode_log_part("", rgame)        # a Spooky runtime's mode lines are in its trace (PAD-1806)
    elif rgame:
        try:
            with open(os.path.join(out, mode_name), encoding="utf-8", errors="replace") as f:
                text = f.read()
            rpart = MRP.mode_log_part(convert(text) if convert else text, rgame)
        except OSError:
            pass
    div = MRP.divergence(read_log_entries(os.path.join(rec, "machine_mode.log")), mine[0], rpart, rgame)
    div["machine_old_runtime"] = bool((info.get("machine") or {}).get("old_runtime"))      # PAD-1829
    text = MRP.summary(div)
    if rgame is None:
        text = "The replay did not record a game of its own, so only the machine's side is shown. " + text
    div["text"] = text
    div["title"] = info.get("started_text", "")
    return div


def offered(mfr):
    """Whether *mfr*'s Emulate tab can replay a game recorded on a machine."""
    # parity: PAD's modes record the games, and only these makers' and eras' modes do (scripts/parity.py CANT)
    if getattr(mfr, "key", "") == "stern":
        return getattr(mfr, "current_era", "") in ("spike2", "spike3")
    return getattr(mfr, "key", "") in ("jjp", "spooky") + tuple(MRP.LOGGED_MAKERS)


def speeds_offered(mfr):
    """Whether that replay can run faster, or jump to a moment of the game."""
    return offered(mfr)


def maker_of(logs):
    """The maker key of *logs* (:func:`machine_replay.read_logs`)."""
    maker = getattr(logs, "maker", "") or ""
    if maker == "jjp" or maker in MRP.LOGGED_MAKERS:
        return maker
    return "spooky" if MRP.is_spooky(logs) else "stern"


def wrong_maker(logs, key):
    """What the card of the *key* tab says about *logs* of another maker's machine, or ""."""
    maker = maker_of(logs)
    if maker == key:
        return ""
    name = {"jjp": "Jersey Jack", "spooky": "Spooky", "stern": "Stern"}.get(maker) or MRP.LOGGED_MAKERS[maker]["name"]
    return ("These logs are from %s %s machine. Pick %s at the top, then replay them on its Emulate tab."
            % ("an" if name[0] in "AEIOU" else "a", name, name))


class MachineReplayMixin(ClipMixin):
    """The card's RPCs. Needs the Emulate tab's ``set``, ``window``, ``_post``, ``_thread``, ``_popen``,
    ``_cmd_root``, ``_after`` and ``_card``."""

    def _mr_init(self):
        self._mr = dict(zip="", games=[], sel=None, why="", cards=[], card="", modes="", run=None, report=None,
                        platform="spike2", live=None,
                        busy=False)
        self._mr_logs = None
        self._mr_proc = None
        self._mr_paths = None
        self._mr_live = None
        self._clip_init()
        self._mr_push()

    #: whose games this card plays, and what they boot from, for the card's words: a "card" image, an "update" file
    #: with the logs from Grab logs, an update with the logs from a "usb" stick (Spooky), or "either" (Dutch Pinball)
    _MR_MAKER, _MR_KIND = "stern", "card"

    def _mr_push(self, **kw):
        self._mr.update(kw)
        self.set(mreplay=dict(self._mr, speeds=list(SPEEDS), kind=self._MR_KIND))

    def _mr_ask(self):
        return self.window.ask_open("emulate_machine_logs", "Pick the logs zip from the machine",
                                    [("Logs zip", "*.zip"), ("All files", "*.*")])

    # ---- the zip and the game ---------------------------------------------------------------
    @rpc
    def mreplay_pick(self, path=None, started=None):
        """Ask for the logs (*path*: these, without asking). *started*: the unix start of the game to pick first
        (PAD-1792: the Network tab's Game timeline hands one game over), else the latest."""
        self._mr_want = started
        path = path or self._mr_ask()
        if not path:
            return ""
        path = os.path.normpath(path)
        self._mr_push(zip=path, games=[], sel=None, clip=None, platform="spike2", why="Reading the logs…", cards=[], card="",
                      report=None,
                      busy=True)

        def run():
            try:
                logs = MRP.read_logs(path)
                why = MRP.why_no_games(logs)
            except MRP.ReplayError as e:
                logs, why = None, str(e)
            self._post(self._mr_read, path, logs, why)
        self._thread(run)
        return path

    def _mr_read(self, path, logs, why):
        if path != self._mr["zip"]:
            return
        other = wrong_maker(logs, self._MR_MAKER) if logs is not None else ""
        if other:
            logs, why = None, other
        self._mr_logs = logs
        games = [dict(i=g.index, label=g.label()) for g in (logs.games if logs else [])]
        self._mr_push(games=games, why=why, busy=False)
        if games:
            pick = games[-1]["i"]                       # the latest game: most often the one asked about
            want = getattr(self, "_mr_want", None)
            if want and logs is not None:
                near = [g for g in logs.games if abs((g.started or 0) - want) <= 3]
                if near:
                    pick = near[0].index
            self.mreplay_select(pick)

    def _mr_game(self):
        logs, sel = self._mr_logs, self._mr["sel"]
        if logs is None or sel is None:
            return None
        return next((g for g in logs.games if g.index == sel), None)

    def _mr_also(self, g):
        """Files to look for *g*'s card among: the tab's card and its folder's images."""
        also = []
        card = self._card()
        if card:
            also.append(card)
            folder = os.path.dirname(card)
            try:
                also += sorted(os.path.join(folder, n) for n in os.listdir(folder)
                               if n.lower().endswith((".raw", ".img")))
            except OSError:
                pass
        return also

    def _mr_no_card(self, g):
        return "Pick the %s %s card image above first: the replay needs the card the machine ran." % (g.title,
                                                                                                       g.version)

    @rpc
    def mreplay_select(self, index):
        self._mr["sel"] = int(index)
        g = self._mr_game()
        if g is None:
            return False
        cards = MRP.card_candidates(self._mr_logs, g, self._mr_also(g))
        self._clip_offer(g)
        self._mr_push(cards=cards, card=cards[0] if cards else "", why="" if cards else self._mr_no_card(g),
                      platform=MRP.platform_of(g))
        return True

    @rpc
    def mreplay_card(self, path):
        if path in self._mr["cards"]:
            self._mr_push(card=path)

    # ---- the run ----------------------------------------------------------------------------
    def _mr_running(self):
        return self._mr_proc is not None and self._mr_proc.poll() is None

    @rpc
    def mreplay_start(self):
        return False if self._clip_busy() else self._mr_begin()

    def _clip_pace(self, g):
        if MRP.platform_of(g) == "spike2":      # parity: only this rig films faster than the game was played (PAD-2709)
            return 60, 0.4                      # a quarter of the time to film, and the drawing
        return super()._clip_pace(g)

    def _clip_begin(self, cut):
        return self._mr_begin()

    def _clip_halt(self):
        self._mr_ctl("stop")

    def _mr_begin(self):
        g = self._mr_game()
        if g is None or not self._mr["card"] or self._mr_running():
            return False
        base = os.path.join(replay_dir(), time.strftime("%Y%m%d-%H%M%S"))
        rec, out = os.path.join(base, "rec"), os.path.join(base, "out")
        try:
            os.makedirs(out, exist_ok=True)
            stage, modes = self._mr_stage(g, os.path.join(base, "stage"))
            MRP.build_recording(self._mr_logs, g, rec, self._mr_boots(self._mr["card"]), modes_dir=stage)
        except (OSError, ValueError, MRP.ReplayError) as e:
            self._mr_push(why="The replay could not be set up: %s" % e)
            return False
        ctl, state = os.path.join(out, "swreplay.ctl"), os.path.join(out, "swreplay.state")
        open(ctl, "w").close()
        self._mr_paths = dict(rec=rec, out=out, ctl=ctl, state=state, start_ms=g.start_ms, end_ms=g.end_ms)
        self._mr_live = dict(machine=read_log_entries(os.path.join(rec, "machine_mode.log")),
                             log=LiveLog(os.path.join(out, "mode.live.log")), key=None)
        cmd = self._mr_command(rec, out, ctl, state, g)
        try:
            self._mr_proc = self._popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL)
        except OSError as e:
            self._mr_push(why="The replay could not start: %s" % e)
            return False
        self._mr_push(modes=modes, report=None, live=None, why="",
                      run=dict(state="starting", line="Taking a free rig and booting the game…", slot=None,
                               at=0, length=max(1, (g.end_ms - g.start_ms) // 1000), speed=1.0, paused=False,
                               fed=0, total=g.edges))
        proc = self._mr_proc

        def read():
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._post(self._mr_line, proc, line)
            proc.wait()
            self._post(self._mr_ended, proc)
        threading.Thread(target=read, daemon=True).start()
        self._after(POLL_MS, self._mr_poll, proc)
        return True

    def _mr_boots(self, card):
        """What the rig boots for *card*, as the rig sees it: one path, or a list of the files that go on in turn."""
        return _wsl(card)

    def _mr_stage(self, g, dest):
        return modes_stage(g, dest)

    def _mr_command(self, rec, out, ctl, state, g):
        # parity: dispatch, Spike 3 and Spike 2 rigs each have their own replay runner
        script = S3_REPLAY if MRP.platform_of(g) == "spike3" else "replayrun.sh"
        return self._cmd_root(script, _wsl(rec), *self._mr_mode(), "--after", "8", "--out", _wsl(out),
                              "--who", "PAD-replay", "--", "--ctl", _wsl(ctl), "--state", _wsl(state))

    def _mr_mode(self):
        """A window to watch, or no window and the stretch a video is made of."""
        clip = self._clip_arg()
        return ("--clip", clip) if clip else ("--show",)

    #: replayrun.sh's step lines, in words for the card
    _STEPS = ((r"copying the card to the rig", "Copying the card to the emulator first. This can take a few minutes."),
              (r"waiting for attract", "Booting the card; the record starts once the game is in attract."),
              (r"handing the game the record", "Replaying the machine's switches."),
              (r"the glass at the end", "Replay over; stopping the game."),
              (r"done \(rig", "Done."),
              (r"did not start", "The game did not start on the rig."),
              (r"no rig of its own", "No rig is free. Stop a run on another rig and try again."))

    def _mr_line(self, proc, line):
        run = self._mr["run"]
        if proc is not self._mr_proc or run is None:
            return
        mm = re.search(r"\] rig (\d+) \(", line)
        if mm:
            run["slot"] = int(mm.group(1))
        if "making the video again at normal speed" in line:
            self._clip_again()
        for pat, words in self._STEPS:
            if re.search(pat, line):
                run["line"] = words
                if "Replaying" in words:
                    run["state"] = "running"
        self._mr_push(run=run)

    def _mr_poll(self, proc):
        if proc is not self._mr_proc or self._mr["run"] is None:
            return
        try:
            with open(self._mr_paths["state"], encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = None
        if st:
            run = self._mr["run"]
            run.update(at=max(0, (int(st.get("at", 0)) - self._mr_paths["start_ms"]) // 1000),
                       speed=st.get("speed", 1.0), paused=bool(st.get("paused")), fed=st.get("fed", 0),
                       total=st.get("total", run["total"]))
            self._mr_push(run=run, **({} if self._clip_arg() else self._mr_live_view(st)))
            self._clip_at(int(st.get("at", 0)) - self._mr_paths["start_ms"], st)
        if proc.poll() is None:
            self._after(POLL_MS, self._mr_poll, proc)

    def _mr_live_view(self, st):
        """``{"live": ...}`` when the replay's mode log or its time moved on since the last look, else ``{}``."""
        lv = self._mr_live
        if not lv or "shift" not in st:
            return {}
        grew = lv["log"].read()
        key = (len(lv["log"].lines), int(st.get("at", 0)) // 250, st["shift"])
        if not grew and key == lv["key"]:
            return {}
        lv["key"] = key
        return dict(live=live_view(lv["machine"], self._mr_paths["start_ms"], lv["log"], st))

    def _mr_ended(self, proc):
        if proc is not self._mr_proc:
            return
        run = self._mr["run"] or {}
        ok = proc.returncode == 0
        run["state"] = "done" if ok else "failed"
        said = run.get("line") or ""
        if not ok and not said.startswith(("The game did not start", "No rig is free")):
            run["line"] = "The replay ended early (code %s). Its log is in %s." % (proc.returncode,
                                                                                    self._mr_paths["out"])
        if self._clip_arg():                                 # PAD-2469: this one was for a video
            self._mr_push(run=None)
            self._clip_replayed(ok, self._mr_paths["out"], run["line"])
            return
        self._mr_push(run=run)
        paths = self._mr_paths

        def check():
            try:
                rep = report(paths["rec"], paths["out"])
                rep["machine"] = rep["machine"][:SHOW_LINES]
                rep["replay"] = rep["replay"][:SHOW_LINES]
            except (OSError, ValueError, MRP.ReplayError) as e:
                rep = dict(text="The two games could not be compared: %s" % e, machine=[], replay=[], scores=[])
            self._post(lambda: self._mr_push(report=rep))
        self._thread(check)

    def _mr_ctl(self, line):
        if not self._mr_running() or not self._mr_paths:
            return False
        with open(self._mr_paths["ctl"], "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        return True

    @rpc
    def mreplay_speed(self, k):
        k = float(k)
        if k not in SPEEDS:
            return False
        return self._mr_ctl("speed %g" % k)

    @rpc
    def mreplay_pause(self):
        run = self._mr["run"] or {}
        return self._mr_ctl("resume" if run.get("paused") else "pause")

    @rpc
    def mreplay_jump(self, seconds):
        try:
            s = float(seconds)
        except (TypeError, ValueError):
            return False
        return self._mr_ctl("jump %d" % (self._mr_paths["start_ms"] + int(s * 1000)))

    @rpc
    def mreplay_stop(self):
        return self._mr_ctl("stop")

    @rpc
    def mreplay_show_report(self, base):
        """The check of a replay that has finished, from its folder (rec/ and out/, as Start replay leaves them)."""
        rep_ = report(os.path.join(base, "rec"), os.path.join(base, "out"))
        rep_["machine"] = rep_["machine"][:SHOW_LINES]
        rep_["replay"] = rep_["replay"][:SHOW_LINES]
        self._mr_paths = dict(self._mr_paths or {}, out=os.path.join(base, "out"))
        self._mr_push(report=rep_)
        return True

    @rpc
    def mreplay_open_folder(self):
        if self._mr_paths and os.path.isdir(self._mr_paths["out"]) and hasattr(os, "startfile"):
            os.startfile(os.path.dirname(self._mr_paths["out"]))     # noqa: S606 - the user's own folder
            return True
        return False


def spooky_modes_stage(update, dest, try_base=None):
    """The overlay a Spooky replay boots with (spkreplayrun.sh hands it to the game as SPK_PAD_OVERLAY):
    ``(dest, what)``. The Modes tab's last Try it of this title and version when there is one (its modes, so their
    lines can be compared), else PAD's runtime alone, which still records the replay's own game to compare."""
    from ..plugins.spooky import custom_modes as SM
    label = SM.label_for_card(update)
    if not label:
        raise MRP.ReplayError("PAD's modes cannot run on %s yet." % os.path.basename(update))
    tried = os.path.join(try_base, label, "pad") if try_base else ""
    if tried and os.path.isfile(os.path.join(tried, "pad_modes.gd")):
        shutil.copytree(tried, dest, dirs_exist_ok=True)
        return dest, "Runs the modes from your last Try it on the Modes tab."
    empty = os.path.join(os.path.dirname(dest), "no_modes")
    os.makedirs(empty, exist_ok=True)
    mk, port = SM.mk(), SM.load_port(label)
    rt = mk.runtime_files(port)
    eng = mk.engine(port)
    if eng == "godot":
        files = [("pad_modes.gd", rt[0])]
    elif eng == "proc":
        files = [("__init__.py", b""), ("padmodes_proc.py", rt[0])] + [       # it imports the others
            (n, os.path.join(os.path.dirname(rt[0]), n)) for n in ("padvideo_proc.py", "padblocks_proc.py", "padcode_proc.py", "padmix_proc.py", "padhold_proc.py", "padown_proc.py", "padlights_proc.py", "padchat_proc.py",
                                                                          "padapiav.py", "padcaptions.py")]
    elif eng == "pinheck":
        raise MRP.ReplayError("A pinHeck game has nowhere to keep its switches, so it cannot be replayed.")
    else:
        files = [("padunity.so", rt[0]), ("PadModes.dll", rt[1])]
    files.append(("modes/title.cfg", mk.title_cfg_text(empty, port).encode("utf-8")))
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    for rel, src in files:      # stage() refuses a folder without modes, so the runtime goes in alone
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if isinstance(src, bytes):
            with open(out, "wb") as f:
                f.write(src)
        else:
            shutil.copyfile(src, out)
    return dest, "Runs PAD's mode runtime without your modes. Use Try it on the Modes tab first to compare the modes too."


class UpdateReplayMixin(MachineReplayMixin):
    """The card of a game that boots from its update file, not from a card image: Spooky's, and
    emulate_replay_makers.py's. Needs ``set``, ``window``, ``_post`` and ``_card``."""

    _STEPS = ((r"waiting for attract", "Booting the update; the record starts once the game is in attract."),
              (r"handing the game the record", "Replaying the machine's switches."),
              (r"the glass at the end", "Replay over; stopping the game."),
              (r"done \(rig", "Done."),
              (r"did not start", "The game did not start on the rig."),
              (r"no rig of its own", "No rig is free. Stop a run on another rig and try again."))

    def _mr_also(self, g):
        update = self._card()
        if not update:
            return []
        folder = os.path.dirname(update)
        try:
            return [update] + sorted(os.path.join(folder, n) for n in os.listdir(folder))
        except OSError:
            return [update]

    def _mr_no_card(self, g):
        return ("Pick the %s %s update file above first: the replay needs the update the machine ran."
                % (self._clip_name(g), g.version))

    def _after(self, ms, fn, *args):
        return self.ctx.loop.after(ms, fn, *args)

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _mr_begin(self):
        # parity: a Mac runs these rigs in a container that starts a game, with no way in for a replay's folders
        if sys.platform == "darwin" and self._mr_game() is not None:
            self._mr_push(why="Replays of this maker's games do not run on a Mac. Use the app on Windows for this.")
            return False
        return super()._mr_begin()

    def _popen(self, cmd, **kw):
        from . import rig
        kw.setdefault("creationflags", rig.CREATE_FLAGS)
        return subprocess.Popen(cmd, **kw)


class SpookyMachineReplayMixin(UpdateReplayMixin):
    """The card on the Emulate Spooky tab (PAD-1806). Needs ``set``, ``window``, ``_post`` and the tab's update
    file (``spooky_emulate_file_var``)."""

    _MR_MAKER, _MR_KIND = "spooky", "usb"

    @staticmethod
    def _clip_name(g):
        from . import emulate_spooky_core as spk
        return next((name for name, key, _files in spk.SUPPORTED if key == g.title), g.title)

    def _mr_ask(self):
        return self.window.ask_open("emulate_machine_logs", "Pick the logs from the machine's USB stick",
                                    [("USB stick logs", "info.txt pad_input_trace *.zip"), ("All files", "*.*")])

    def _card(self):
        return (self.spooky_emulate_file_var.get() or "").strip().strip('"')

    def _mr_stage(self, g, dest):
        try_base = None
        modes = self.window.service("modes") if hasattr(self.window, "service") else None
        if modes is not None and hasattr(modes, "_spk_try_base"):
            try_base = modes._spk_try_base()
        return spooky_modes_stage(self._mr["card"], dest, try_base)

    def _mr_command(self, rec, out, ctl, state, g):
        from . import emulate_spooky_core as spk
        return spk.rig_cmd_root("spkreplayrun.sh", _wsl(rec), *self._mr_mode(), "--after", "8", "--out", _wsl(out),
                                "--who", "PAD-replay", "--", "--ctl", _wsl(ctl), "--state", _wsl(state))
