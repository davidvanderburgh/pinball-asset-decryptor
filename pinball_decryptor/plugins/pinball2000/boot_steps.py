"""PAD-2571: a Pinball 2000 start, read as steps for ``core/boot_steps.py``
from what ``tools/p2k_emu/watch.sh`` prints.  ``progress`` lines are the
emulator's one download; ``== Chips ==`` comes whether or not there is work
behind it, so it lights the game's step only."""

from ...core.boot_steps import READY, SETUP, LineBoot, Step


class Pinball2000Boot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game (about 10 seconds)…", 65),)
    RULES = ((r"progress (?P<pct>\d+)", SETUP, "Downloading the emulator… %d%%"),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))
