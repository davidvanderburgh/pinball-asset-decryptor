"""PAD-2510: an Arabian Nights start, read as steps for ``core/boot_steps.py``
from what ``tools/pedretti_emu/watch.sh`` prints.  ``== Unpack ==`` comes
whether or not there is work behind it, so only a line of the work lights it."""

from ...core.boot_steps import READY, UNPACK, LineBoot, Step


class PedrettiBoot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game (a few seconds)…", 65),)
    RULES = ((r"progress (?P<pct>\d+)", UNPACK, "Unpacking the game… %d%%"),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))
