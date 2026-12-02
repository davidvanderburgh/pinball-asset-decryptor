"""GAME HISTORY: the operator's switch for the machine's own game history, in the game's service menu (PAD-1790).

The machine records every game it plays in ``/dump/pad_history`` (PAD's flight recorder, pad-rec.so, and
core/machine_history.py on the PC). The app turns that off and wipes it from Machine care; this row lets the operator
do the same at the machine:

    0 Off    nothing more is recorded (crash records go on)
    1 On     every game is recorded (the default)
    2 Clear  every recorded game is deleted, and recording stops

It is ticked on the Service menu tab, like the boot menu's rows: a row of its own, or one of the shared MORE SETTINGS
rows. :data:`CFG_NAME` beside the mode runtime says where its value is. The runtime acts on a change only (the value
read the same for a few seconds after it changed), never on the value it finds at start-up, so the app's switch and
the row each win at their last change. Off leaves a file ``off`` in the history folder, Clear a ``wipe`` file too,
which the recorder carries out.
"""

KEY = "game_history"
#: Off / On / Clear, stored 0 / 1 / 2
MENU_NAMES = ("Off", "On", "Clear")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 2 is On
MENU_DEFAULT = 2
#: the help line on the machine (63 characters at most)
MENU_HELP = "On: records every game for the app. Clear deletes all, then Off"
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "history.cfg"
#: the Service menu tab's words for the row
WHERE = ("Adds a Game History row to the operator menu (On by default). On: the machine records every game, and "
         "this app copies the games when it finds the machine. Off: nothing more is recorded. Clear: every "
         "recorded game is deleted and recording stops.")


def cfg_text(live):
    """``history.cfg``: the row's value word *live* (the game's address of the value, or the runtime's shared word on
    the MORE SETTINGS rows, :data:`.menu_settings.SHARED_BASE` and up)."""
    return "row\t0x%08x\n" % (int(live) & 0xffffffff)
