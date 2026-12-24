"""PAD-2414: a Chicago Gaming start, read as steps for ``core/boot_steps.py`` from
what ``tools/cgc_emu/watch.sh`` and ``tools/cgcpf_emu/watch.sh`` print.  Both print
``== Unpack ==`` whether or not there is work behind it, so it lights nothing: only
a line of the work does."""

from ...core.boot_steps import READY, UNPACK, LineBoot, Step


class CgcBoot(LineBoot):
    MIDDLE = (Step("game", "Game", "Starting the game (under a minute)…", 65),)
    RULES = ((r"progress (?P<pct>\d+)", UNPACK, "Unpacking the game… %d%%"),
             (r"== Game ==", "game", ""),
             (r"== Ready ==", READY, ""))
