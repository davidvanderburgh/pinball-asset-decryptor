"""Inactivity pauses timers on every maker that runs it (PAD-1022 Stern Spike 2, PAD-2164 JJP, Spooky, Pinball
Brothers, Barrels of Fun, American Pinball, Dutch Pinball).

While nobody plays the ball for a few seconds, the game's timers and hurry-ups wait, and they run on when the ball is
played again. None of the stock JJP, Spooky, Pinball Brothers, Barrels of Fun, American Pinball or Dutch Pinball games
does this by itself (PAD-2164's survey, tools/jjp_emu/MODES.md "Inactivity pauses timers").

The numbers every runtime shares live here. Each maker's part is its own code:

* Stern Spike 2: ``plugins/stern/idle_pause.py`` (the project's tick writes idle.cfg; the game's own ALLOW INACTIVITY
  TO PAUSE TIMERS setting is the row, and "inactive" means no score);
* JJP, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball: title.cfg ``idle_pause = on`` in
  the shared mode-file format adds an Inactivity Pauses Timers row (On by default) to the operator menu; "inactive"
  means no playfield switch, as every one of those runtimes sees the switches but not always the score. The row's
  words are ``tools/jjp_emu/mkjjpmodes.py`` ``IDLE_ROW`` (``tests/test_pad2164_idle_pause.py`` pins them together).
"""

#: seconds with no play before the timers wait (Stern's games use 6 too)
SECONDS = 6
#: makers whose mode runtime pauses from title.cfg's ``idle_pause`` (the mode-file format)
MODE_FILE_MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp")


def offered(mfr):
    """Whether *mfr*'s current platform can pause the game's timers when nobody plays."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    if key == "stern":      # parity: each Stern era has its own mode runtime
        # parity: Spike 3's games read their own ALLOW INACTIVITY TO PAUSE TIMERS (plugins/stern/idle_pause.py
        # NO_SETTING_TITLES census), so only Spike 2's Guardians needs the runtime's rule
        return getattr(mfr, "_era", "") == "spike2"
    return key in MODE_FILE_MAKERS
