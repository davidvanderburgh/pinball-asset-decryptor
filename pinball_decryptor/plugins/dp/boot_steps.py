"""PAD-2414: a Dutch Pinball start, read as steps for ``core/boot_steps.py`` from
what ``tools/dp_emu/watch.sh`` prints.  The headers it prints whether or not there
is work behind them (``== Prepare ==``) light nothing: only a line of the work does."""

from ...core.boot_steps import COPY, READY, LineBoot, Step


class DpBoot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game…", 60),
              Step("check", "Check", "Checking that the game stays up…", 85))
    RULES = ((r"progress (?P<pct>\d+)", COPY, "Copying the game off the image… %d%%"),
             (r"== Game ==", "game", ""),
             (r"Ready: ", "check", ""),
             (r"== Ready ==", READY, ""))
