"""PAD-2414: a JJP start, read as steps for ``core/boot_steps.py`` from what
``tools/jjp_emu/watch.sh`` prints, and after that from ``status.sh``: the script
ends once the game has lived for two seconds, long before its first picture."""

from ...core.boot_steps import LineBoot, Step

RESTORE = Step("restore", "Restore image", "Restoring the image…")
AT_MENU = "At the boot menu: pick a game in its window."


def _num(info, key):
    try:
        return int(info.get(key) or 0)
    except ValueError:
        return 0


class JjpBoot(LineBoot):
    """*restart*: the game alone boots again, on a machine that is up."""

    MIDDLE = (Step("machine", "Machine", "Setting up the machine…", 55),
              Step("game", "Game", "Booting the game…", 75))
    RULES = ((r"\s*sda\d+: (?P<pct>\d+)%$", RESTORE, "Restoring the image… %d%%"),
             (r"\s*sda\d+: restoring ", RESTORE, ""),
             (r"== jail ==", "machine", ""),
             (r"== build ", "machine", "Building the emulator (only after an update)…"),
             (r"== dongle ==", "machine", "Checking the security key…"),
             (r"== (audio|boards) ==", "machine", "Setting up the machine…"),
             (r"== game", "game", ""))
    WAITS = True

    def __init__(self, serial=0, restart=False):
        super().__init__(serial)
        self._lamps = 0                 # the lamp counter's last reading
        self._rises = 0                 # readings in a row it went up
        if restart:
            self.go("game")

    def up(self, info):
        return _num(info, "game_procs") > 0

    def status(self, info):
        if _num(info, "selector_procs") and not self.up(info):
            self._gone = 0
            self.go("game", AT_MENU)
            return
        if self.ended(self.up(info)):
            return
        # A game writes its lamps once at power-up, long before its first
        # picture (Guns N' Roses: 34 writes, then 14 seconds of nothing).
        # They keep changing only once its light show runs.
        lamps = _num(info, "led_writes")
        self._rises = self._rises + 1 if 0 < self._lamps < lamps else 0
        self._lamps = lamps
        if self._rises >= 2:
            self.ready()
        else:
            self.go("game", "Booting the game…")
