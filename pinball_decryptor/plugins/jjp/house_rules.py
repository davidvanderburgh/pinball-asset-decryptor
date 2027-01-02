"""The settings house rules switch on a Jersey Jack machine (PAD-2815): its part of :mod:`...core.house_rules`.

Every setting is a file of its own, one 8-byte number (see :mod:`.settings`), and each boot writes ``adj_info.json``: every
setting's name, file and limits.  The list is the machine's own, so a title is known by it: read on Guns N' Roses and The
Godfather, whose system settings are the same."""
import json
import posixpath
import struct

from ...core import live_settings as L
from . import settings as S

ROOT = "/jjpe/perm/vf/"
#: setting: its file, then the menu's name for it on a title that calls the file something else
KEYS = {"balls": ("ballspergame", "balls per game"), "extra_balls": ("maxgameeb", "game extra ball limit"),
        "ball_save": ("ballsavetime", "ball save time"), "tilt_warnings": ("tilt_warnings", "tilt warnings start"),
        "volume": ("mastervol", "master volume"), "free_play": ("freeplay", "free play"),
        "competition": ("competition", "competition mode")}
#: the menu keeps this one at or above the tilt warnings a game starts with
TILT_MOST = "tilt_warnings_maxv2"


def _rows(info):
    """``{setting: its row}`` of a parsed ``adj_info.json``.  A mode's own rows (``Ball Save Time`` is one, too) don't
    count."""
    rows = S.rows_from({k: v for k, v in info.items() if k in ("system", "pricing", "audio") and isinstance(v, list)})
    got = {}
    for setting, (name, label) in KEYS.items():
        row = next((r for r in rows if r["name"] == name), None) or next((r for r in rows if r["label"].lower() == label), None)
        if row:
            got[setting] = row
    return got


class JjpRules(L.FileRules):
    def __init__(self, machine, game, files, rows):
        self.rows = rows
        super().__init__(machine, game, files)

    def read(self, data):
        named = {posixpath.basename(p): p for p in data}
        knobs, self._at = {}, {}
        for setting, row in self.rows.items():
            if row["name"] not in named:
                continue
            self._at[setting] = named[row["name"]]
            now = _number(data[self._at[setting]])
            if setting in ("free_play", "competition"):
                steps = L.flag(0, 1)
            else:
                steps = (L.volumes if setting == "volume" else L.numbers)(row["min"], min(row["max"], 999))
            knobs[setting] = L.Knob(steps, now)
        self._most = named.get(TILT_MOST)
        return knobs

    def edit(self, data, setting, own):
        new = dict(data, **{self._at[setting]: struct.pack("<q", own)})
        if setting == "tilt_warnings" and self._most and _number(data[self._most]) < own:
            new[self._most] = struct.pack("<q", own)
        return new

    def scores(self):
        """They are in files of their own, none of which is read or written here."""
        return b""


def _number(raw):
    if len(raw) != 8:
        raise ValueError("a setting is not a number")
    return struct.unpack("<q", raw)[0]


def Rules(machine, game):
    info = L.LiveFiles(machine, "echo %sinfo/adj_info.json" % ROOT)
    if not info.data:
        raise L.error(L.NONE_YET)
    try:
        rows = _rows(json.loads(next(iter(info.data.values())).decode("utf-8", "replace")))
    except (ValueError, AttributeError):
        raise L.error(L.UNREAD % "the game's own list of them is damaged") from None
    names = [r["name"] for r in rows.values()] + [TILT_MOST]
    return JjpRules(machine, game, L.LiveFiles(machine, "for f in %s; do echo %sadj/$f; done" % (" ".join(names), ROOT)), rows)
