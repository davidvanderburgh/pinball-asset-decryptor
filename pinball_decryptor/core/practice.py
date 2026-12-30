"""Practice mode on every maker that runs it (PAD-2004 Stern, PAD-2132 JJP, Spooky, Pinball Brothers,
PAD-2357 Barrels of Fun, American Pinball, Dutch Pinball).

A player picks one mode at the start of a game and plays only that mode, as a practice game: each player plays it
once, the ball drains a moment after the mode ends, and the game ends after the last player. Practice games keep
off the game's high scores and the score feed.

The numbers every runtime shares live here. Each maker's rows are drawn by its own code:

* Stern Spike 2 and Spike 3: ``plugins/stern/mode_select.py`` (modeselect.cfg, the runtime's PRACTICE rows);
* Stern Spike 1: title.cfg ``practice = on``, the top row of the settings page (``tools/padvm/padpage.h``) and
  ``tools/padvm/s1/s1_practice.h`` (PAD-2745);
* the other makers: title.cfg ``practice = on`` in the shared mode-file format
  (``tools/jjp_emu/MODES.md`` "Practice mode"), rows from ``tools/jjp_emu/mkjjpmodes.py`` ``practice_rows``, which
  carries the same numbers (``tests/test_pad2132_practice.py`` pins them together).
"""

#: PRACTICE BALL SAVE: seconds in steps of SAVE_STEP. Stern's top is the operator's pick (60 by default); the mode-file
#: makers offer up to SAVE_TOP. The save never runs longer than SAVE_MOST seconds.
SAVE_STEP = 5
SAVE_TOP = 60
SAVE_MOST = 120
#: PRACTICE AUTO QUIT: seconds with no flipper press before a practice game ends, 0 = off
QUIT_STEP = 5
QUIT_TOP = 120
QUIT_DEFAULT = 15
#: how long after the practiced mode ends the flippers go off and the ball drains (Stern's PRC_END_QUIET_MS)
END_QUIET_MS = 1500
#: the menu entry for one mode: "PRACTICE: <name>", the name cut to fit the menu's line
ENTRY_PREFIX = "PRACTICE: "
ENTRY_CHARS = 31

#: makers whose mode runtime plays practice games from title.cfg's ``practice`` (the mode-file format)
MODE_FILE_MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp")


def save_values(top=SAVE_TOP):
    """[0, 5, ... top]: the Practice Ball Save row's seconds (0 shows as Off)."""
    return list(range(0, top + 1, SAVE_STEP))


def quit_values(top=QUIT_TOP):
    """[0, 5, ... top]: the Practice Auto Quit row's seconds (0 shows as Off)."""
    return list(range(0, top + 1, QUIT_STEP))


def entry(name):
    """The menu line for practising *name*."""
    return ENTRY_PREFIX + " ".join((name or "").split())[:ENTRY_CHARS - len(ENTRY_PREFIX)]


def offered(mfr):
    """Whether *mfr*'s current platform can play practice games."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    if key == "stern":      # parity: each Stern era has its own mode runtime
        return getattr(mfr, "_era", "") in ("spike1", "spike2", "spike3")  # parity: the eras before have no mode runtime
    return key in MODE_FILE_MAKERS
