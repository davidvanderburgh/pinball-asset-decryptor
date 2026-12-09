"""MODE SELECT: start any of the game's own modes from the start menu, for testing a card on the machine (PAD-2004).

DoomWalrus666 asked to pick any game mode from the main start menu and have it start at once, as the Emulate tab's
Start a mode does (PAD-1988), to try replacement videos, sounds and other assets on the real machine; with a service
menu row to turn it on and off, and Insider Connected not active while it is on.

Ticked on the Service menu tab, the card gets a MODE SELECT row in the game's own service menu:

    0 Off   the start menu is the game's own
    1 On    the start menu's MODE CHALLENGE entry also steps through the game's own modes (the default)

The Write puts :data:`CFG_NAME` beside the mode runtime (:func:`cfg_text`): where the row keeps its value, ``only``
when the card has no modes and no co-op, and one ``mode`` line per mode the card's port can start
(:func:`.game_mode_start.modes`, the Emulate tab's list). Picked, the game plays a whole Standard game and the game's own
start of the mode is called as its ball starts. While the row is On, the game's scores, events and achievements stay on
the machine (the Insider gate); on a card with modes they always do.

Only the start menus that step one entry through any number of modes have room for the list (the frame menus:
Godzilla, Avengers: Infinity Quest, Foo Fighters); :func:`menu_fits` says whether a port's has.
"""

KEY = "mode_select"
#: Off / On, stored 0 / 1
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 2 is On
MENU_DEFAULT = 2
#: the help line on the machine (63 characters at most)
MENU_HELP = "Lets the start menu begin any of the game's modes at once."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "modeselect.cfg"
#: the Service menu tab's words for the row
WHERE = ("Lets you start any of the game's own modes from the start menu, to test new videos and sounds on the "
         "machine. On by default. On: hold both flippers in attract, go to MODE CHALLENGE and step to a mode with "
         "the flippers; it starts as the ball does. Scores are not sent to Insider Connected. Off: the start menu "
         "is the game's own.")


def menu_fits(port_text):
    """The card's start menu can step through the game's modes (a frame menu, ``site challenge_menu_frame``)."""
    for line in (port_text or "").splitlines():
        w = line.split()
        if len(w) >= 2 and w[0] == "site" and w[1] == "challenge_menu_frame":
            return True
    return False


def cfg_text(live, modes=(), only=False):
    """``modeselect.cfg``: the row's value word *live* (the game's address of the value, or the runtime's shared word
    on the MORE SETTINGS rows), ``only`` for a card of nothing else, then each of *modes*
    (:func:`.game_mode_start.modes`' dicts) as ``mode <route> <n> TAB <name>``."""
    lines = ["row\t0x%08x" % (int(live) & 0xffffffff)]
    if only:
        lines.append("only")
    for m in modes:
        name = " ".join(str(m.get("label", "")).split())[:39]
        if name and m.get("route") and str(m.get("n", "")).isdigit():
            lines.append("mode\t%s %s\t%s" % (m["route"], m["n"], name))
    return "\n".join(lines) + "\n"
