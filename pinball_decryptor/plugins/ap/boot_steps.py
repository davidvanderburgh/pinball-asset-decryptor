"""PAD-2414: a American Pinball start, read as steps for ``core/boot_steps.py`` from
what ``tools/ap_emu/watch.sh`` prints.  The headers it prints whether or not there
is work behind them (``== Setup ==``, ``== Prepare ==``) light nothing: only a line of the work does."""

from ...core.boot_steps import READY, SETUP, UNPACK, LineBoot, Step


def _unpacking(pct):
    """prepare.py: decrypting is the first half, unpacking the rest."""
    return "%s the game… %d%%" % ("Decrypting" if pct < 50 else "Unpacking", pct)


class ApBoot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game…", 60),
              Step("check", "Check", "Checking that the game stays up…", 85))
    RULES = ((r"note: first start", SETUP, "Setting up the emulator (once, a minute or two)…"),
             (r"decrypting ", UNPACK, "Decrypting the game…"),
             (r"progress (?P<pct>\d+)", UNPACK, _unpacking),
             (r"== Game ==", "game", ""),
             (r"Ready: ", "check", ""),
             (r"== Ready ==", READY, ""))
