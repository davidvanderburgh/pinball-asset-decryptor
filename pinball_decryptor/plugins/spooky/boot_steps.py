"""PAD-2414: a Spooky start, read as steps for ``core/boot_steps.py`` from
what ``tools/spooky_emu/watch.sh`` prints.  The headers it prints whether or not there
is work behind them (``== Unpack ==``) light nothing: only a line of the work does."""

from ...core.boot_steps import READY, SETUP, START, UNPACK, LineBoot, Step


class SpookyBoot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game (a minute or two)…", 65),)
    RULES = ((r"Setting up the games' Python", SETUP, "Setting up the games' Python (once)…"),
             (r"progress (?P<pct>\d+)", UNPACK, "Unpacking the game… %d%%"),
             (r"== Board ==", START, ""),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))


class PinheckBoot(LineBoot):
    """The dot-matrix games: ``tools/pinheck_emu/window.py`` prints these."""

    MIDDLE = (Step("game", "Game", "Booting the game…", 65),)
    RULES = ((r"== Unpack ==", UNPACK, ""),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))
