"""A start menu layout in the older form (folders PAD fills whole, entries not set up yet) for the start menu tests: PAD's
example layout until 2026-12-23."""

from pinball_decryptor.plugins.stern.practice_menu import _n

SAMPLE = [
    _n("BASIC TRAINING", "folder", [_n("TARGET PRACTICE", "hold"), _n("SCOOPS AND LOOPS", "hold")]),
    _n("FLIPPER TRAINING", "folder", [_n("FLIPPER SKILLS 1", "flipper"), _n("FLIPPER SKILLS 2", "hold"),
                                      _n("FLIPPER SKILLS 3", "hold")]),
    _n("FUNCTION TRAINING", "folder", [_n("BATTLE SELECT", "hold"), _n("MULTIBALL 1", "hold"),
                                       _n("MULTIBALL 2", "hold")]),
    _n("GAME MODES", "modes"),
]
