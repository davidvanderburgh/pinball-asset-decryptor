"""Eleven made-up co-op characters for the tests (PAD-2701: the app ships none), as an owner's own characters file."""
import json

from pinball_decryptor.plugins.stern import coop_play as CP

_SETS = ("longer_save", "powerups", "ally", "bridge", "addball", "maser", "building", "spot", "action_save", "heat_ray",
         "tier2")

RAW = {"game": "Test", "theme": {"title": "PICK ONE", "accent": "#40c040"},
       "characters": [{"name": "PLAYER %s" % chr(65 + i), "sub": "Made up", "powers": list(CP.ABILITY_POWERS[k])}
                      for i, k in enumerate(_SETS)]}
RAW["characters"][5].update(powers=CP.ABILITY_POWERS["maser"] + ["perk_loop_2x"], header="SIX AT ONCE")


def characters():
    """The cast in :func:`coop_play.load_characters`' shape."""
    return CP._characters({"pick": True, "list": RAW["characters"], "theme": RAW["theme"]})


def write(path):
    """The cast as a characters file at *path*."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(RAW, f)
    return str(path)
