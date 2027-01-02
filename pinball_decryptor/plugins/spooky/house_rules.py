"""The settings house rules switch on a Spooky machine (PAD-2815): Spooky's part of :mod:`...core.house_rules`.

Every engine Spooky used keeps them its own way.  Looney Tunes is a Barrels of Fun file, Rick and Morty and Alice Cooper are
American Pinball's.  The Unity games have JSON, in one of these shapes (seen in each game's own files)::

    "balls_per_game": {"options": [1, 5], "increments": 1, "which": 3, "value": 3, ...}         Evil Dead, Texas Chainsaw,
    "free_play": {"options": ["ON", "OFF"], "increments": 0, "which": 0, "value": "ON", ...}    Halloween, Ultraman
    "balls_per_game": {"min": 1, "max": 5, "current_value": 3, "step": 1, ...}                  Scooby-Doo
    "free_play": {"options": ["OFF", "ON"], "current_value": 1, ...}
    "BALLS PER GAME": "3"                                                                       Beetlejuice

Only a value's own characters are changed: Scooby-Doo keeps its high scores in the same file."""
import json
import re

from ...core import live_settings as L
from ..ap.house_rules import ProcRules
from ..bof.house_rules import GodotRules, find

KEYS = {"balls": ("balls_per_game", "BALLS PER GAME"),
        "extra_balls": ("maximumExtraBalls", "extra_balls", "MAX EXTRA BALLS"),
        "ball_save": ("ball_save_timer", "BALL SAVE TIMEOUT"),
        "tilt_warnings": ("tilt_warnings", "tilt_warnings_max", "tilt_warnings_per_game", "TILT WARNINGS"),
        "volume": ("main_volume", "master_volume", "MASTER VOLUME"),
        "free_play": ("free_play", "FREE PLAY"),
        "competition": ("tournamentModeSetting", "tournament_mode", "TOURNAMENT MODE")}
#: Beetlejuice's file has no limits: these are the ones in its program (v2026.09.15.11, SettingsManager)
BEETLEJUICE = {"balls": (1, 5), "extra_balls": (0, 10), "ball_save": (0, 60), "tilt_warnings": (0, 10), "volume": (0, 11)}
SWITCHES = ("free_play", "competition")


def _entry(text, key):
    """The match of *key* and its value: a block without blocks in it, or a string."""
    got = list(re.finditer(r'"%s"\s*:\s*(\{[^{}]*\}|"[^"\\]*")' % re.escape(key), text))
    if len(got) > 1:
        raise ValueError("%s is there twice" % key)
    return got[0] if got else None


def _on(choice):
    return str(choice).lower() in ("on", "true", "yes", "1")


def _knob(setting, one):
    if isinstance(one, str):                                            # Beetlejuice
        if setting in SWITCHES:
            return L.Knob(L.flag("0", "1"), one)
        return _range(setting, *BEETLEJUICE[setting], 1, int(one))
    if "min" in one:                                                    # Scooby-Doo
        return _range(setting, one["min"], one["max"], one["step"], one["current_value"])
    now = one["which"] if "which" in one else one["current_value"]
    options = one["options"]
    if one.get("increments"):
        return _range(setting, options[0], options[1], one["increments"], one["value"])
    if len(options) != 2 or _on(options[0]) == _on(options[1]):
        raise ValueError("%s has choices PAD doesn't know" % setting)
    on = 0 if _on(options[0]) else 1
    return L.Knob((L.any_or_none if setting == "extra_balls" else L.flag)(1 - on, on), now)


def _range(setting, low, high, step, now):
    if not all(type(n) is int for n in (low, high, step, now)) or low >= high:
        raise ValueError("%s is no number" % setting)
    return L.Knob((L.volumes if setting == "volume" else L.numbers)(low, high, step), now)


class UnityRules(L.FileRules):
    def read(self, data):
        knobs, self._at = {}, {}
        for path in self.files.paths:
            text = data[path].decode("utf-8")
            for setting, names in KEYS.items():
                for key in names:
                    hit = _entry(text, key)
                    if hit and setting not in knobs:
                        knobs[setting] = _knob(setting, json.loads(hit.group(1)))
                        self._at[setting] = path, key
        return knobs

    def edit(self, data, setting, own):
        path, key = self._at[setting]
        text = data[path].decode("utf-8")
        hit = _entry(text, key)
        block, one = hit.group(1), json.loads(hit.group(1))
        if isinstance(one, str):
            new = json.dumps(str(own))
        elif "which" in one:
            value = own if one.get("increments") else one["options"][own]
            new = _field(_field(block, "which", own), "value", value)
        else:
            new = _field(block, "current_value", own)
        return dict(data, **{path: (text[:hit.start(1)] + new + text[hit.end(1):]).encode("utf-8")})


def _field(block, name, value):
    new, times = re.subn(r'("%s"\s*:\s*)("[^"]*"|[^,}\s]+)' % name, lambda m: m.group(1) + json.dumps(value), block)
    if times != 1:
        raise ValueError("a setting has no %s" % name)
    return new


_YAML = "echo %s/game_user_settings.yaml; echo %s/game_user_settings.yaml.bak; echo %s/game_default_settings.yaml"
#: the first of these a machine has is its game's
PLACES = (
    (UnityRules, "/game/code/config/beetlejuice_settings.json", "echo /game/code/config/beetlejuice_settings.json"),
    (UnityRules, "/game/code/config/settings.json", "echo /game/code/config/settings.json"),
    (UnityRules, "/game/game_settings/gameplay_settings.json",
     "for f in gameplay_settings _machine_pricing AV_settings; do echo /game/game_settings/$f.json; done"),
    (UnityRules, "/game/_machine_standard.json", "echo /game/_machine_standard.json; echo /game/_machine_pricing.json"),
    (ProcRules, "/game/RickAndMorty/config/game_user_settings.yaml", _YAML % (("/game/RickAndMorty/config",) * 3)),
    (ProcRules, "/game/code/config/game_user_settings.yaml", _YAML % (("/game/code/config",) * 3)),
)
FIND = ("".join('if [ -f %s ]; then %s; el' % (test, then) for _cls, test, then in PLACES)
        + "se for u in /home/*/.local/share /root/.local/share /game; do "
        + find("$u/godot/app_userdata") + " && break; done; fi")


def Rules(machine, game):
    files = L.LiveFiles(machine, FIND)
    cls = next((c for c, test, _then in PLACES if test in files.data), GodotRules)
    return cls(machine, game, files)
