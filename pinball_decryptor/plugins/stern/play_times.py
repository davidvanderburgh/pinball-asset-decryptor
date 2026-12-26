"""Play times on a Stern Spike 2 or Spike 3 card (PAD-2470): the PLAY TIMES row and the mode runtime's
``playtimes.cfg``.

:mod:`pinball_decryptor.core.play_times` holds the times, the PIN and the minutes a day. The runtime
(pad_mode_runtime.c "PLAY TIMES") reads the machine's local time through the game's own function and, with the row On
and a game not allowed now, keeps the Start button from the game and asks for the PIN on the screen: the flippers
change a digit, Start takes it. The right PIN starts one game.
"""
import os
from collections import namedtuple

from ...core import play_times as P

KEY = "play_times"
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 1 is Off
MENU_DEFAULT = 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Asks for a PIN to start a game outside the play times."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "playtimes.cfg"
#: the PIN panel's letters, beside it
GFX_NAME = "playtimes.padgfx"
FONT_PX = 56
#: the Service menu tab's words for the row
WHERE = ("Asks for a PIN to start a game outside the hours you pick here, or once the day's minutes are used up. Off by "
         "default: the operator turns it on in the menu. It goes by the machine's own clock, and a game already going "
         "plays on.")

#: what the runtime needs of a game program: its local time function's address, and its buttons
#: (:func:`.cabinet_buttons.switch_ids`)
Facts = namedtuple("Facts", "clock buttons")
_NEEDED = ("start", "left", "right")
_BUTTONS = _NEEDED + ("action", "door")


def facts(elf):
    """:class:`Facts` of the game program *elf* (Spike 2 or Spike 3); ValueError when play times cannot run on it."""
    from . import cabinet_buttons as CB, quiet_hours as QH
    elf = bytes(elf)
    wide = elf[:4] == b"\x7fELF" and elf[4] == 2
    clock = QH._clock64(QH._code64(elf)) if wide else QH.find_clock(elf)
    if not clock:
        raise ValueError("the machine's clock was not found in this game's program")
    ids = CB.switch_ids(elf)
    if any(not ids.get(b) for b in _NEEDED):
        raise ValueError("the Start and flipper buttons were not found in this game's program")
    return Facts(clock, {b: int(ids[b]) for b in _BUTTONS if ids.get(b)})


def refusal(elf):
    """Why play times cannot run on the game program *elf*, "" when they can."""
    try:
        facts(elf)
    except ValueError as e:
        return str(e)
    return ""


def cfg_text(live, spec, found, only=False):
    """``playtimes.cfg``: the row's value word *live*, the project's *spec* (:func:`core.play_times.clean`) and
    :func:`facts`. *only*: nothing else of ours is on the card, so it keeps Insider Connected."""
    lines = ["row\t0x%x" % int(live), "open %d" % P.minutes(spec["open"]), "close %d" % P.minutes(spec["close"]),
             "pin %d" % int(P.pin_text(spec["pin"]), 10), "minutes %d" % spec["minutes"], "clock 0x%x" % found.clock,
             "gfx " + GFX_NAME]
    lines += ["sw_%s %d" % b for b in found.buttons.items()]
    return "\n".join(lines + ["only"] * bool(only)) + "\n"


def write(folder, live, spec, found, only=False):
    """``playtimes.cfg`` and its letters in *folder*: ``(cfg path, letters path)``."""
    from . import gfx_set
    folder = str(folder)
    os.makedirs(folder, exist_ok=True)
    gfx = os.path.join(folder, GFX_NAME)
    gfx_set.write(gfx, [], [gfx_set.ttf_font(None, FONT_PX, name="notice")])    # Pillow's own face
    cfg = os.path.join(folder, CFG_NAME)
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(live, spec, found, only))
    return cfg, gfx
