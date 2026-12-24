"""PAD-2414: a Pinball Brothers start, read as steps for ``core/boot_steps.py`` from
what ``tools/pb_emu/watch.sh`` prints.  The headers it prints whether or not there
is work behind them (``== Unpack ==``) light nothing: only a line of the work does."""

from ...core.boot_steps import READY, SETUP, START, UNPACK, LineBoot, Step


class PbBoot(LineBoot):
    """Predator's rig, and Alien's, ABBA's and Queen's (``pbio_emu``), which
    names the part it unpacks and gives no percentage."""

    MIDDLE = (Step("game", "Game", "Starting the game (under a minute)…", 65),)
    RULES = ((r"== Setup ==", SETUP, "Setting up the emulator (once, about 700 MB)…"),
             (r"progress (?P<pct>\d+)", UNPACK, "Unpacking the game… %d%%"),
             (r"Restoring ", UNPACK, "Restoring the machine's disk from its image…"),
             (r"Unpacking ", UNPACK, "Unpacking the update…"),
             (r"== Board ==", START, ""),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))
