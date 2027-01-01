"""Emulate Pinball 2000 tab (PAD-2571): run Revenge From Mars or Star Wars
Episode I on this PC from the dumps of the machine's chips, on tools/p2k_emu.
It is the Chicago Gaming tab (webui/tabs/emulate_cgc.py) with another rig and
other words.  The game's own window is the playfield, so there is no virtual
one; the keyboard works the switches and the Keys card lists it.

Exports ``pinball2000_emulate_file_var`` (the run logic persists it per project).
"""

from .. import emulate_pinball2000_core as core
from .. import macbox
from ...core import rigslot
from ...plugins.pinball2000.boot_steps import Pinball2000Boot
from .emulate_cgc import CELLS, EmulateCGCTab


class EmulatePinball2000Tab(EmulateCGCTab):
    ns = "emulate_pinball2000"
    key = "Emulate Pinball 2000"
    exports = ("pinball2000_emulate_file_var",)
    PLAYLOG = "pinball2000"              # the Sound and video log: webui/emulate_playlog.py

    core = core
    FILE_KEY = "pinball2000_emulate_file"
    BOX = THREAD = DEFAULT_KIND = "p2k"
    BOOT = Pinball2000Boot
    MAKER = "Pinball 2000"
    INTRO = ("Run Revenge From Mars or Star Wars Episode I on this PC, with the "
             "sounds you put in its chips.\n"
             "Pick a zip with all the machine's chips: your own dumps, or the zip "
             "Write made from them. A game update in the zip is played too. The first Start downloads the Encore emulator "
             "from its maker's page (about 3 MB).")
    FILE_TIP = ("A zip of all the machine's chips: U100 to U107, U109, U110 and the "
                "28F800. Add the files of a game update to play that version. The zip is "
                "only read, never changed.")
    VOLUME_TIP = ("The game's sound on this PC. Volume and Mute work while the game "
                  "plays.")
    NOT_HERE = ("The Pinball 2000 emulator runs on Windows and on a Mac. "
                "It does not run on a Linux computer.")
    MISSING = ("The Pinball 2000 emulator is missing from tools/p2k_emu - "
               "this install looks incomplete.")
    PICK_FIRST = "Pick a zip with all the machine's chips first."
    BROWSE = ("Select a Pinball 2000 machine's chips",
              [("Pinball 2000 chips", "*.zip;*.rom;*.bin"), ("All files", "*.*")])
    START_LOG = ("starting %s (a first start downloads the emulator; later starts "
                 "take about 10 seconds).")
    LOG_PREFIX = "Pinball 2000: "
    SLOTS_LOG = "Pinball 2000"
    SAVE_STATES = False     # parity: the emulator can't freeze this machine's computer
    WARM_START = False
    PLAYFIELD = False
    # the game reports no switch or lamp counts
    CELLS = tuple(c for c in CELLS if c[1] not in ("switches", "lamps"))

    def __init__(self, window):
        super().__init__(window)
        self.set(keys=core.keys_for(""))
        if core.in_box():
            self.set(playfield=True, switches_label="Game window",
                     switches_tip="Shows the running game in Screen Sharing.")

    def file_path(self):
        path = super().file_path()
        if not path:
            card = (self.window.extract_input_var.get() or "").strip()
            path = card if self.core.nearly(card) else ""
        return path

    def _open_switches(self, info=None):
        """The game's own window is all there is.  On a Mac it is on the
        container's screen, which Screen Sharing shows."""
        if rigslot.hidden() or not self.core.in_box():
            return False
        if info is None or not int(info.get("running") or 0):
            info = self._read_status()
        up = int((info or {}).get("running") or 0)
        return macbox.open_screen(
            self._log, "Pinball 2000", self.BOX,
            self.core.rig_cmd("playfield") if up else None, shows="the game")

    def _title_note(self, _name, info):
        return self.core.flash_note(self.file_path(), info)

    def _apply(self, info):
        super()._apply(info)
        title = (info.get("title_name") if self._last_up
                 else self.core.title_of(self.file_path()))
        self.set(keys=self.core.keys_for(title))


TAB = EmulatePinball2000Tab
