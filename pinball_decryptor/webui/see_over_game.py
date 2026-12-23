"""PAD-2289: "See it in the game" in the Emulate tabs of the makers other than Stern.

Mixed into every one of those tabs through ``RigTabMixin`` (emulate_jjp_common.py). The project's file,
or the replacement picked for it, is staged as a mode that plays at ball start
(``plugins/see_over_game.py``), the stock game is started with it, and coin, Start and the launch button
are pressed (``tools/see_over_game.sh``) until the mode's STARTED line is in the runtime's log.

A click stops and restarts a run this card started. A run of the user's own is left alone.
"""
import importlib
import os
import re
import subprocess
import time

from ..core import see_in_game as SIG
from . import see_in_game as WSG

#: how long after Start, and after the launch, the mode has to start before both are done again
PRESS_S = 8.0
PLUNGE_S = 6.0
#: from the emulator being up to giving up (a cold game shows its attract screens after a minute or two)
TRIES_S = 420.0
STOP_S = 90.0
SOUND_S = 12.0

TEXT_STARTING = "Starting the emulator. %s plays when a ball starts."
TEXT_RESTARTING = "Restarting the emulator to play %s…"
TEXT_BUSY = "The emulator is busy starting or stopping. Try again in a moment."
TEXT_USER_RUN = "The emulator is already running. Stop it, then click See it in the game again."
TEXT_NO_BALL = "%s did not play: no ball was in play. Start a game in the emulator and launch the ball."
TEXT_NO_SOUND = "%s did not play: the game started its mode but never played the sound."
TEXT_NO_CLIP = "%s did not play: the game started its mode but never played the clip."
TEXT_NO_RUNTIME = "%s did not play: the game started without the app's mode in it. The log below says more."


def adapter(mfr):
    """The maker's adapter (``plugins/see_over_game.py``), or None."""
    from ..plugins import see_over_game as SOG
    key = getattr(mfr, "key", "")
    # parity: dispatch, a Stern Spike 2 game is asked for the asset itself (see_in_game.py)
    if key == "stern":
        key = getattr(mfr, "_era", "") or ""
    return SOG.MAKERS.get(key)


class OverGameMixin(WSG.SeeCard):
    """The run behind the menu entry, for one maker's Emulate tab."""

    def _see_init(self):
        super()._see_init()
        self._see_own = False            # the run that is up was started here
        self._see_starting = False

    def _see_rig_starting(self):
        """Every ``_start_async`` says a run is starting: this card's, or somebody's."""
        self._see_own = self._see_starting

    def _see_base(self):
        """The folder the staged modes are in."""
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), "see_in_game")

    def see_asset(self, kind, rel, project, edited=False):
        """Play *rel* over a game; the replacement picked for it, when there is one."""
        maker = adapter(self.window.current_mfr)
        if maker is None:
            return False
        picks = self._see_picks()
        src = picks.get((kind, rel)) or os.path.join(project, *rel.split("/"))
        svc = self.window.service({SIG.IMAGE: "images"}.get(kind, kind)) if (kind, rel, "sharpen") in picks else None
        return self._see_begin(os.path.splitext(os.path.basename(rel))[0], maker, kind, rel, project, src, svc)

    # -- on the loop ---------------------------------------------------
    def _see_state(self):
        """"idle", "busy", "own" (up, started here) or "user" (up, started by the user)."""
        if self._busy:
            return "busy"
        if not self._last_up:
            return "idle"
        return "own" if self._see_own else "user"

    def _see_launch(self, maker, source, staged):
        self._see_starting = True
        try:
            maker.launch(self, source, staged)
        finally:
            self._see_starting = False
        return self._busy

    # -- on the worker -------------------------------------------------
    def _see_sharpened(self, alive, svc, rel, src):
        """PAD-2290: *src* as a build puts it in the game with "Sharpen with AI" ticked, or *src* itself
        where that changes nothing or can't be made (a build makes it bigger the plain way then too)."""
        from ..core import sharpen
        try:
            job = None if svc._sh_blocked(rel) else (svc._sh_entry(rel, look=True) or (None, None))[1]
            if job is None:
                return src
            if not job.done() and not sharpen.ready():
                sharpen.prepare(cancel=lambda: not alive())
            return job.run(cancel=lambda: not alive())
        except Exception:                               # noqa: BLE001
            return src

    def _see_run(self, alive, say, maker, kind, rel, project, src, sharp=None):
        from ..plugins import see_over_game as SOG
        plan = SOG.plan(maker.key, project, kind, rel)
        if not plan.targets:
            return plan.why
        state = self._see_call(self._see_state)
        if state == "user":
            return TEXT_USER_RUN
        if state == "busy":
            return TEXT_BUSY
        missing = self._see_call(maker.needs, self)
        if missing:
            return missing
        say((TEXT_RESTARTING if state == "own" else TEXT_STARTING) % plan.name)
        if sharp is not None:
            src = self._see_sharpened(alive, sharp, rel, src)
        try:
            name, staged = SOG.prepare(plan, src, self._see_base())
        except SOG.Cannot as exc:
            return str(exc)
        if not alive():
            return ""
        if state == "own":
            self._see_call(self._stop_async)
            if not self._see_until(alive, lambda: not self._busy and not self._last_up, STOP_S):
                return TEXT_BUSY if alive() else ""
        if not self._see_call(self._see_launch, maker, plan.source, staged):
            return WSG.TEXT_NO_START
        # no limit while the tab is busy: a first start unpacks the whole game
        while alive() and self._busy:
            time.sleep(0.5)
        if not self._see_until(alive, lambda: self._last_up, 15.0):
            return WSG.TEXT_NO_START if alive() else ""
        return self._see_play(alive, say, plan, maker, name)

    def _see_until(self, alive, test, secs):
        end = time.monotonic() + secs
        while alive():
            if test():
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.3)
        return False

    def _see_play(self, alive, say, plan, maker, name):
        say(WSG.TEXT_BOOTING)
        end = time.monotonic() + TRIES_S
        loaded = False
        while alive() and time.monotonic() < end:
            if not self._last_up:
                return WSG.TEXT_ENDED % plan.name
            got, started = self._see_log(maker, name)
            if started:
                key, text = {SIG.AUDIO: ("sound", TEXT_NO_SOUND) if maker.says_sound else None,
                             SIG.VIDEO: ("clip", TEXT_NO_CLIP) if maker.says_clip else None}.get(plan.kind) or ("", "")
                if key and not self._see_until(
                        alive, lambda: self._see_out(maker, name, key) or not self._last_up, SOUND_S):
                    return text % plan.name if alive() else ""
                return SIG.seen_text(plan, plan.target)
            if got and not loaded:
                loaded = True
                say(WSG.TEXT_COIN)
            if not loaded:
                time.sleep(2.0)
                continue
            for act, secs in (("press", PRESS_S), ("plunge", PLUNGE_S)):
                self._see_rig(maker, act)
                if self._see_until(alive, lambda: self._see_log(maker, name)[1] or not self._last_up, secs):
                    break
        if not alive():
            return ""
        return (TEXT_NO_BALL if loaded else TEXT_NO_RUNTIME) % plan.name

    def _see_log(self, maker, name):
        """``(the runtime has written its log, the mode has started)``."""
        out = self._see_rig(maker, "log", name)
        m = re.search(r"@@loaded (\d+)\s+@@started (\d+)", out)
        return (m.group(1) != "0", m.group(2) != "0") if m else (False, False)

    def _see_out(self, maker, name, key):
        """The runtime's log says the mode's own *key* ("sound" or "clip") went out."""
        m = re.search(r"@@%s (\d+)" % key, self._see_rig(maker, "log", name))
        return bool(m and m.group(1) != "0")

    def _see_rig(self, maker, act, *args):
        """``tools/see_over_game.sh`` on this tab's rig -> what it printed."""
        core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % maker.key)
        # the JJP switches are in memory only root can write
        run = core.rig_cmd_root if maker.key == "jjp" else core.rig_cmd    # parity: dispatch, each rig's own user
        try:
            r = subprocess.run(run("../see_over_game.sh", maker.key, act, *args), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            return str(exc)
        return r.stdout.decode("utf-8", "replace")


class Spike3Run(OverGameMixin):
    """The same run on the Stern Emulate tab, for a Spike 3 card: that tab's own words for its state,
    its Stop and its rig."""

    def __init__(self, emu):
        self._emu = emu
        self._see_own = self._see_starting = False
        self.window = emu.window
        self._see_call = emu._see_call
        self._see_picks = emu._see_picks
        self._see_begin = self._begin

    def _begin(self, name, *args):
        # the tab's own card, one wait at a time; the run behind it is this class's
        return self._emu._see_begin(name, *args, run=self._see_run)

    @property
    def _last_up(self):
        """The game is running. While the tab's own launcher runs, its last word says so: the tab
        itself counts as up from the moment the launcher starts unpacking the card."""
        e = self._emu
        return (e._s3_foot or ("",))[0] == "run" if e._launched() else bool(e._last_up)

    @property
    def _busy(self):
        e = self._emu
        return bool(e._starting or e._stopping or e._preparing is not None or (e._launched() and not self._last_up))

    def _stop_async(self):
        self._emu.stop()

    def _see_launch(self, maker, source, staged):
        self._see_starting = True
        try:
            return bool(maker.launch(self._emu, source, staged))
        finally:
            self._see_starting = False

    def _see_rig(self, maker, act, *args):
        slot = self._emu._s3_slot
        if slot is None:
            return ""
        from . import emulate_rig as rig
        try:
            r = subprocess.run(rig.spike3_see_cmd(slot, act, *args), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            return str(exc)
        return r.stdout.decode("utf-8", "replace")
