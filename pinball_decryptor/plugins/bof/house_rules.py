"""The settings house rules switch on a Barrels of Fun machine (PAD-2815), and on Spooky's Looney Tunes, which keeps them
the same way: BoF's part of :mod:`...core.house_rules`.

The game's ``user_settings.cfg`` is a Godot text file, one block a setting (``balls_per_game={ "current": 3, ...,
"max_value": 10, ... }``), and ``user_settings_backup.cfg`` the same again, which the game takes when the first can't be
read.  Only the ``current`` values are changed, in both; the file is not written anew."""
import re

from ...core import live_settings as L

#: setting: the names it has, by title; the first the file has counts
KEYS = {"balls": ("balls_per_game",), "extra_balls": ("extra_ball_limit",), "ball_save": ("ball_save_timer",),
        "tilt_warnings": ("tilt_warnings",), "volume": ("volume_master_j", "volume_master_godot", "volume_master"),
        "free_play": ("free_play",), "competition": ("tournament_mode",)}
_NUMBER = r"-?\d+(?:\.\d+)?"


def _block(text, key):
    """The match of *key*'s block, or None.  Two of them is a file PAD doesn't know."""
    got = list(re.finditer(r"^%s=\{\r?\n(.*?)^\}" % re.escape(key), text, re.M | re.S))
    if len(got) > 1:
        raise ValueError("%s is there twice" % key)
    return got[0] if got else None


def _field(block, name):
    got = re.search(r'^"%s": (.*?),?\r?$' % name, block, re.M)
    if not got:
        raise ValueError("a setting has no %s" % name)
    return got.group(1)


class GodotRules(L.FileRules):
    def read(self, data):
        text = data[self.files.paths[0]].decode("utf-8")
        knobs, self._key = {}, {}
        for setting, names in KEYS.items():
            key = next((n for n in names if _block(text, n)), None)
            if key is None:
                continue
            block, self._key[setting] = _block(text, key).group(1), key
            now = _field(block, "current")
            if setting in ("free_play", "competition"):
                knobs[setting] = L.Knob(L.flag("false", "true"), now)
                continue
            low, high, step = (_field(block, n) for n in ("min_value", "max_value", "increments"))
            if not all(re.fullmatch(_NUMBER, n) for n in (now, low, high, step)):
                raise ValueError("%s is no number" % key)
            number = float if "." in low + high + step else int
            low, high, step, now = (number(n) for n in (low, high, step, now))
            knobs[setting] = L.Knob((L.volumes if setting == "volume" else L.numbers)(low, high, step), now)
        return knobs

    def edit(self, data, setting, own):
        out = {}
        for path, raw in data.items():
            text = raw.decode("utf-8")
            m = _block(text, self._key[setting])
            if m:
                block = re.sub(r'^("current": ).*?(,?\r?)$', lambda g: g.group(1) + str(own) + g.group(2), m.group(1), count=1,
                               flags=re.M)
                text = text[:m.start(1)] + block + text[m.end(1):]
            out[path] = text.encode("utf-8")
        return out


#: the game's file first, then its copy; of several games' folders the one last used
find = ('D=$(ls -td %s/*/user_settings.cfg | head -n 1); [ -n "$D" ] && echo "$D" && echo "${D%%.cfg}_backup.cfg"').__mod__


class Rules(GodotRules):
    FIND = find("/home/pinball/.local/share/godot/app_userdata")
