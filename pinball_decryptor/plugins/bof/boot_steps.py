"""PAD-2414: a Barrels of Fun start, read as steps for ``core/boot_steps.py`` from
what ``tools/bof_emu/watch.sh`` prints.  The headers it prints whether or not there
is work behind them (``== Decrypt ==``) light nothing: only a line of the work does."""

from ...core.boot_steps import READY, START, LineBoot, Step


DECRYPT = Step("decrypt", "Decrypt", "Decrypting the game…")


class BofBoot(LineBoot):
    #: the script starts the stand-in boards, then the game, then waits for
    #: the game to find them
    MIDDLE = (Step("game", "Game", "Starting the game…", 60),
              Step("boards", "Boards", "Waiting for the game to find its boards…", 80))
    RULES = ((r"progress (?P<pct>\d+)", DECRYPT, "Decrypting the game… %d%%"),
             (r"== Boards ==", START, ""),
             (r"== Game ==", "game", ""),
             (r"pid=\d", "boards", ""),
             (r"== Ready ==", READY, ""))
