"""What a Pinball Brothers update or installer is (PAD-2128, My machines).

PB's ``.upd`` names carry a build only sometimes, and in no one spelling
(``pbpp_predator_game_1_0_1.upd`` is 1.0.1; ``pbap412.upd`` could be ABBA or
Alien, which share the ``pbap`` prefix): the game comes from the update's
contents (:mod:`.formats`), the build from an unambiguous name only.

No code check: pinballbrothers.com refuses the app's reads (HTTP 403, measured
2026-12-14), and PAD never works around a site that says no.
"""

import os
import re

_NAME = re.compile(r"_(\d+)_(\d+)(?:_(\d+))?\.(?:upd|iso)$", re.I)


def titles():
    from .games import GAME_DB
    return {k: v["display"] for k, v in GAME_DB.items()}


def version_words(v):
    return ".".join(str(x) for x in v or ())


def identify(path):
    from .manufacturer import PBManufacturer
    game = PBManufacturer().detect(path)
    if game is None:
        return None
    m = _NAME.search(os.path.basename(path))
    return game.key, (tuple(int(x) for x in m.groups() if x) if m else ())
