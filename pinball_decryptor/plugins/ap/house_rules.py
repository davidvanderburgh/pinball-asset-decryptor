"""The settings house rules switch on an American Pinball machine (PAD-2815), and on Spooky's P-ROC games, which run the
same framework: American Pinball's part of :mod:`...core.house_rules`.

``game_user_settings.yaml`` holds the values, ``game_default_settings.yaml`` beside the game what its menu offers.  The
value's own few characters are changed, in the file and in its ``.bak``, which the game takes when the file is damaged."""
import re

from ...core import live_settings as L
from ...core.maker_machines import AP_CONFIG
from . import settings as S

KEYS = {"balls": ("Balls Per Game",),
        "extra_balls": ("Max Number of Extra Balls", "Maximum Extra Balls", "Extra Ball Limit", "Allow Extra Balls"),
        "ball_save": ("Ball Save Timer",), "tilt_warnings": ("Tilt Warnings",),
        "volume": ("Initial volume", "Main volume"), "free_play": ("Free Play",),
        "competition": ("Tournament Mode", "Tournament Rules")}
_ON, _OFF = ("on", "yes", "enabled", "true"), ("off", "no", "disabled", "false")
#: a user file smaller than this is taken for a damaged one when the game starts, and its .bak used
SMALLEST = 2000


def _float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _volume_steps(options):
    """A volume's menu: ``[0,11.5]`` by .5 is Python's ``range``: the end itself is not in it."""
    low, high = options
    return L.volumes(int(low), int(high) - (1 if float(high).is_integer() else 0))


class ProcRules(L.FileRules):
    def read(self, data):
        self._template = next(p for p in data if p.endswith("default_settings.yaml"))
        rows = {(r["group"], r["label"]): r for r in S.settings_rows(data[self._template].decode("utf-8"))}
        entries = {(e["group"], e["key"]): e for e in S.parse_settings(data[self._template].decode("utf-8"))}
        text = data[self._live()].decode("utf-8")
        found = S.parse_user(text)
        knobs, self._at = {}, {}
        for setting, names in KEYS.items():
            at = next((k for n in names for k in found if k[1].lower() == n.lower() and k in entries), None)
            if at is None:
                continue
            now, row = found[at][2], rows.get(at)
            words = [str(S._scalar(t)).lower() for t in row["tokens"]] if row and row["tokens"] else []
            if setting == "volume":
                options = [_float(t) for t in S._split_list(entries[at]["attrs"]["options"][0])]
                steps = (_volume_steps(options) if len(options) == 2
                         else L.volumes(int(options[0]), int(options[-1]), int(options[1] - options[0]) or 1))
                now = _float(now)
            elif row and row["kind"] == "number":
                steps, now = L.numbers(row["min"], row["max"], row["step"]), int(now)
            elif len(words) == 2 and set(words) <= set(_ON + _OFF):
                on, off = (next(t for t, w in zip(row["tokens"], words) if w in kind) for kind in (_ON, _OFF))
                steps = (L.any_or_none if setting == "extra_balls" else L.flag)(off, on)
                now = on if str(S._scalar(now)).lower() in _ON else off
            elif words:
                steps = [(0 if w in _OFF else int(w), t, "None" if w in _OFF else w) for t, w in zip(row["tokens"], words)]
                now = next((t for t, w in zip(row["tokens"], words) if w == str(S._scalar(now)).lower()), steps[0][1])
            else:
                continue
            knobs[setting], self._at[setting] = L.Knob(steps, now), at
        return knobs

    def _live(self):
        return next(p for p in self.files.paths if p.endswith("user_settings.yaml"))

    def edit(self, data, setting, own):
        out = dict(data)
        for path, raw in data.items():
            if path == self._template:
                continue
            text = raw.decode("utf-8")
            hit = S.parse_user(text).get(self._at[setting])
            if hit:
                out[path] = (text[:hit[0]] + str(own) + text[hit[1]:]).encode("utf-8")
        return out

    def check(self, path, data):
        if len(data) < SMALLEST:
            raise L.error("This machine's settings file is too small for its game to take. Play a game on it, then try again.")


class Rules(ProcRules):
    FIND = (AP_CONFIG + '; S=$(cat /usr/local/lib/pad/src); G=${S%/*}; '
            'echo "$C/local_config/game_user_settings.yaml"; echo "$C/local_config/game_user_settings.yaml.bak"; '
            'for f in "$G" "$S" /game/*; do f=$f/config/game_default_settings.yaml; [ -f "$f" ] && echo "$f" && break; done')
