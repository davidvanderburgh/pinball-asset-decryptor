"""The three form rows for what a mode of ours does about the game's own modes (PAD-2487): the words every maker's
Modes tab shows for ``game_modes``, ``hold_multiballs`` and ``allow_game_modes``, and the names the last one picks from."""

from . import mode_rules_form as RF   # PAD-2493

KEYS = ("game_modes", "hold_multiballs", "allow_game_modes")

LABELS = {"game_modes": "The game's own modes", "hold_multiballs": "Hold off multiballs too",
          "allow_game_modes": "Game modes still allowed"}

DEFAULTS = {"game_modes": "hold", "hold_multiballs": "yes"}

#: a choice's words in its list
CHOICES = {"game_modes": {"hold": "Wait until this mode ends", "pause": "Pause this mode while one runs",
                          "end": "End this mode when one starts", "ignore": "Run alongside this mode"},
           "hold_multiballs": {"yes": "Yes", "no": "No"}}

HELP = {
    "game_modes": "Keeps the game's own modes and multiballs from starting while this mode runs. They can start again "
                  "when it ends. On by default.",
    "hold_multiballs": "Yes: the game's multiballs wait until this mode ends. No: they can still start. Yes by default.",
    "allow_game_modes": "The game modes you pick here can still start while this mode runs. None by default.",
}
#: The Wizard of Oz: nothing there can be kept from starting
HELP_NO_HOLD = ("Sets what this mode does when one of the game's own modes runs. By default it pauses, and carries on "
                "when the game's mode ends.")


def field(k, meta, hold=True, pinheck=False):
    """*meta*, a form field as the page gets it, with the row's own words when *k* is one of :data:`KEYS`."""
    if k not in KEYS:
        return RF.field(k, meta, pinheck)       # PAD-2493
    out = dict(meta, label=LABELS[k], help=HELP[k] if hold or k != "game_modes" else HELP_NO_HOLD)
    if k == "game_modes":
        out.update(kind="choice", choices=list(meta["choices"] or ("hold", "end", "ignore")))
    if k in CHOICES:
        out["words"] = CHOICES[k]
    else:
        out["kind"] = "held_names"
    return out
