"""The settings house rules switch on a Spike 2 or Spike 3 machine (PAD-2777): Stern's part of
:mod:`...core.house_rules`.

The same seven settings are in every Stern game of both kinds under the same words.  Only the live settings file is
written (:mod:`.settings_store`): the game copies it to its second store itself when it starts."""
import re

from .saved_settings import COPY, LIVE, Saved
from .score_store import StoreError
from .settings_store import Settings

CAPTIONS = {"balls": "BALLS PER GAME", "extra_balls": "EXTRA BALL LIMIT", "ball_save": "BALL SAVE TIME",
            "tilt_warnings": "TILT WARNINGS", "volume": "MASTER VOLUME SETTING", "free_play": "FREE PLAY",
            "competition": "COMPETITION MODE"}
_NONE = "The machine has no saved settings yet. Play a game on it, then try again."
_PIN = ("{ cd /usr/local/padmode 2>/dev/null || cd /games/pad/padmode 2>/dev/null; } && "
        "grep '^pin ' playtimes.cfg 2>/dev/null; true")


def _error(text):
    from ...core.machine_care import CareError
    return CareError(text)


class Rules:
    def __init__(self, machine, game):
        self._saved = Saved(machine, game, _NONE)
        self.title = self._saved.title
        try:
            self._set = Settings(self._saved.data[LIVE], self._saved.data[COPY])
            self._at = {k: self._set.get(c) for k, c in CAPTIONS.items()}
        except StoreError as e:
            raise _error("This machine's settings can't be read: %s." % e) from None

    def get(self, setting):
        return self._at[setting]

    def limits(self, setting):
        return self._set.limits(CAPTIONS[setting])

    def fit(self, setting, value):
        low, high = self.limits(setting)
        return max(low, min(high, value)) if low <= high else value

    def put(self, setting, value):
        if self._at[setting] is not None:
            self._at[setting] = self._set.put(CAPTIONS[setting], value)
        return self._at[setting]

    def scores(self):
        return self._set.scores()

    def write(self, machine):
        self._saved.write(machine, {LIVE: self._set.file()}, "The settings could not be changed. They are as they were.")


def pin(machine):
    """The Play times PIN on the machine's card (:mod:`.play_times`), or ''."""
    from ...core import machine_care
    got = re.search(r"^pin (\d{1,4})\s*$", machine_care._sh(machine, _PIN, 20), re.M)
    return "%04d" % int(got.group(1)) if got else ""
