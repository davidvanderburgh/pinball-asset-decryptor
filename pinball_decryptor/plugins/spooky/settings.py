"""PAD-2140: factory default settings and high-score names for Spooky's
P-ROC games, Rick and Morty and Alice Cooper's Nightmare Castle.

Both run SkeletonGame, as American Pinball's games do: the defaults are the
YAML templates ``config/game_default_settings.yaml`` and
``config/game_default_data.yaml``, read and written by
:mod:`..ap.settings`.  Their ``.pkg`` is the same AES-256-CBC ZIP, with
Spooky's own keys.

Spooky's Unity and Godot games (Halloween, Ultraman, Beetlejuice,
Scooby-Doo, Evil Dead, Texas Chainsaw, Looney Tunes) keep their defaults
inside the game program, so they have no defaults this can change."""

import os

from ..ap import settings as AP

#: what the tab says for a Spooky game it can't change
NOT_THIS_GAME = ("This game keeps its factory settings inside the game "
                 "program, so they can't be changed here. Rick and Morty "
                 "and Alice Cooper's Nightmare Castle can.")

KEYED = ("rm_pkg", "ac_pkg")


def read(path):
    """:class:`~core.default_settings.Defaults` of a Rick and Morty or Alice
    Cooper ``.pkg``, or of an extracted project folder of one."""
    if os.path.isdir(path):
        try:
            return AP.read(path)
        except ValueError:
            raise ValueError(NOT_THIS_GAME)
    from .crypto import AES_KEYS
    from .formats import detect_game
    gf = detect_game(path)
    fmt = gf.format_type if gf else None
    if fmt in KEYED:
        return AP.read(path, AES_KEYS[fmt])
    if fmt == "aes_pkg":
        # a renamed package: its name no longer says which game's key
        for k in KEYED:
            try:
                return AP.read(path, AES_KEYS[k])
            except Exception:                           # noqa: BLE001
                continue
    raise ValueError(NOT_THIS_GAME)


def bake(source, values, names, log=None):
    """``(n, {relative path: new bytes})`` for an extracted project folder:
    as :func:`..ap.settings.bake`."""
    return AP.bake(source, values, names, log=log)
