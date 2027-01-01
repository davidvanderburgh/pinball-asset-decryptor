"""Save states for the makers whose game is a PC program (PAD-2523): Barrels of
Fun, Spooky, American Pinball, Pinball Brothers, Dutch Pinball and Pedretti.

One set of scripts (``tools/xbox_emu``) serves all their rigs.  A game can be
saved only when it was STARTED in a container of its own (``PAD_SAVES=1``),
where the processor draws it, so the card has a tick box for that.  Its scripts
and its status then need root (a save is another user's processes).  Such a start
also keeps its boot, and the next one starts from it (PAD-2591).

A tab gives ``BOX_RIGS``, ``SAVES_DEFAULT`` and ``_box_core``, puts
``_saves_env()`` in its start's environment, asks its status through
``_box_status`` and opens its playfield window with ``env=_window_env()``.
"""

import os
import sys
import threading

from . import compat
from . import rig as _rig
from .emulate_jjp_common import audio_ctl_file, load_audio_ctl
from .rpc import rpc
from .save_slots import REWIND_TIP, SaveSlotsMixin
from ..core import rigslot

STATES_TIP = ("A save state keeps the running game as it is, mid-ball too, and goes "
              "back to it whenever you like. The game's settings and high scores go "
              "back with it.")
SAVES_TIP = ("Starts the game so that it can be saved. Its next start skips the boot, also "
             "after you change pictures, videos or sounds. The processor draws the game "
             "instead of the graphics card, so a game with heavy 3D graphics runs slower. "
             "Takes effect the next time the game starts.")
NO_STATES_MAC = "Save states work on Windows only. On a Mac the game can't be saved."
NOT_BOXED = ("This game can't be saved the way it was started. Tick Allow save "
             "states, then stop the game and start it again.")


class BoxSavesMixin(SaveSlotsMixin):
    #: the rig, or a maker's rigs, as tools/xbox_emu/boxrigs.sh names them
    BOX_RIGS = ""
    #: is "Allow save states" ticked until someone unticks it?
    SAVES_DEFAULT = True
    #: the sound follows Volume / Mute live (else Mute counts at the start)
    SAVES_LIVE_SOUND = True

    #: Rewind works on a game started with "Allow save states" only
    REWIND_NEEDS_SAVES = True
    REWIND_TIP = REWIND_TIP.format(where="playfield window's") + " The game has to be started with Allow save states."

    SLOTS_LIST = "boxslots.sh"
    SLOTS_SAVE = "boxsave.sh"
    SLOTS_LOAD = "boxload.sh"
    SLOTS_LOAD_NEEDS_GAME = False       # a load starts the game by itself

    @property
    def _box_core(self):
        """The tab's rig commands (webui/emulate_*_core.py)."""
        raise NotImplementedError

    def _init_box_saves(self):
        self._init_slots()
        self._boxed = False
        self.saves_var = self.var("saves", "bool", self.SAVES_DEFAULT)
        self.set(tips={"states": STATES_TIP, "saves": SAVES_TIP, "rewind": self.REWIND_TIP}, slots=[],
                 save_states=True, saves_tick=True, rewind_needs_saves=self.REWIND_NEEDS_SAVES,
                 slots_enabled=self._slots_ok(),
                 slots_sum=NO_STATES_MAC if self._box_core.in_box() else "")

    # what a start and a status poll take from here ----------------------
    def _saves_env(self):
        # PAD_WARM: from the saved boot, when the edit allows it (PAD-2591, core/box_warm.py)
        return (["PAD_SAVES=1", "PAD_WARM=1"] if self._slots_ok() and self.saves_var.get() else []) + \
            self._rewind_env()

    def _box_status(self, **kw):
        """The rig's status.  As root on Windows: that is who can look into a
        saved game's container."""
        core = self._box_core
        cmd = core.rig_cmd_root if self._slots_ok() else core.rig_cmd
        info = self._run_status(cmd("status.sh", **kw))
        if not self._late:
            self._boxed = info.get("boxed") == "1"
        return info

    def _window_env(self):
        """The playfield window's environment: it asks a game that can be saved
        as root (appf.py, bofpf.py, dppf.py)."""
        return dict(os.environ, PAD_BOXED="1") if self._boxed else None

    # the Save states card -----------------------------------------------
    def _slots_ok(self):
        # parity: criu, which freezes the game, is in the app's own Linux on Windows only, not in the Mac's container
        return (sys.platform == "win32" and not self._box_core.in_box()
                and self._box_core.rig_available() and self._box_core.platform_ok())

    def _slots_rig(self, args):
        """The rig (or rigs) a script is for."""
        return self.BOX_RIGS

    def _slots_cmd(self, *args):
        env = rigslot.board_env()
        if args[0] == self.SLOTS_LOAD:
            muted = not self.SAVES_LIVE_SOUND and load_audio_ctl()[1]
            env = ["PAD_VISIBLE=1", "PAD_AUDIO=%d" % (0 if muted else 1)] + self._rewind_env()
            if self.SAVES_LIVE_SOUND:
                env.append("PAD_AUDIO_CTL=%s" % _rig.wsl_path(audio_ctl_file()))
            env += rigslot.board_env() + rigslot.quiet_env() + self._plog_env()
        return self._box_core.rig_cmd_root(
            "../xbox_emu/" + args[0], self._slots_rig(args), *args[1:], env=env)

    def _running(self):
        return self._last_up

    @rpc
    def slot_save(self):
        if self._running() and not self._boxed:
            compat.messagebox.showinfo("Save state", self._cannot_save())
            return None
        return super().slot_save()

    def _cannot_save(self):
        return NOT_BOXED

    def _slot_load(self, ref):
        """The saved game takes the place of the running one: a start of its
        own, so Start waits for it and the playfield window opens again."""
        if self._busy or self._refuse_off():
            return
        self._busy = True
        self._go_busy = True
        self._set_go("Loading…", False)
        self._close_switches()
        self._before_load(ref)
        self._plog_new_run()

        def work():
            try:
                if self._slot_run((self.SLOTS_LOAD, ref), "load") == 0:
                    self._started_here = True
                    self._open_switches()
            finally:
                self._release()

        threading.Thread(target=work, daemon=True, name="pad-box-load").start()

    def _before_load(self, ref):
        """A tab's own preparation for a load."""
