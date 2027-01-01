"""Emulate Pedretti tab (PAD-2510): run Tales of the Arabian Nights on this PC
from its update zip, on tools/pedretti_emu.  It is the Chicago Gaming tab
(webui/tabs/emulate_cgc.py) with another rig and other words: the rig speaks
the same protocol, and uses that one's board, windows and sound.

Exports ``pedretti_emulate_file_var`` (the run logic persists it per project).
"""

from .. import emulate_pedretti_core as core
from ...plugins.pedretti.boot_steps import PedrettiBoot
from ..box_saves import BoxSavesMixin
from ..emulate_project import PlayProjectMixin
from ..save_slots import REWIND_TIP
from .emulate_cgc import EmulateCGCTab


class EmulatePedrettiTab(PlayProjectMixin, BoxSavesMixin, EmulateCGCTab):
    ns = "emulate_pedretti"
    key = "Emulate Pedretti"
    exports = ("pedretti_emulate_file_var",)
    PLAYLOG = "pedretti"                 # the Sound and video log: webui/emulate_playlog.py

    core = core
    FILE_KEY = "pedretti_emulate_file"
    BOX = THREAD = DEFAULT_KIND = "pedretti"
    BOOT = PedrettiBoot
    MAKER = "Pedretti Gaming"
    INTRO = ("Run Tales of the Arabian Nights on this PC. The emulator runs the "
             "machine's own program and stands in for its boards, so every "
             "switch, lamp and coil works.\n"
             "Pick the game's update (.zip), one from Pedretti Gaming or one you "
             "built with this app. Funhouse 2.0 can't be played: its updates "
             "leave out the Linux its program needs.")
    FILE_TIP = ("The game's update (.zip). It is only read: the emulator unpacks "
                "it once, so the next start is quicker.")
    NOT_HERE = ("The Pedretti Gaming emulator runs on Windows and on a Mac. "
                "It does not run on a Linux computer.")
    MISSING = ("The Pedretti Gaming emulator is missing from tools/pedretti_emu - "
               "this install looks incomplete.")
    PICK_FIRST = "Pick the game's update (.zip) first."
    BROWSE = ("Select a Tales of the Arabian Nights update",
              [("Pedretti Gaming update", "*.zip"), ("All files", "*.*")])
    LOG_PREFIX = "Pedretti: "
    # save states (webui/box_saves.py), not Chicago Gaming's own scripts
    SLOTS_LOG = "Pedretti"
    BOX_RIGS = "pedretti"
    REWIND_NEEDS_SAVES = False      # its runs keep a history either way (PAD-2735)
    REWIND_TIP = REWIND_TIP.format(where="playfield window's")
    WARM_START = False          # Chicago Gaming's way; BoxSavesMixin._saves_env asks for this rig's
    _box_core = core

    def __init__(self, window):
        super().__init__(window)
        self._init_box_saves()
        self._init_project(self.pedretti_emulate_file_var)    # PAD-2770

    def on_show(self):
        super().on_show()
        self._project_show()

    def cancel(self):
        self._project_cancel()
        return super().cancel()

    def _status_of(self, kind):
        info = self._box_status(kind=kind)
        info["_kind"] = kind
        return info


TAB = EmulatePedrettiTab
