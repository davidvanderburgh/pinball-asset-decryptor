"""PAD-2600: Duel. The DUEL row on a Stern Spike 2 card, this machine's name, and the mode runtime's ``duel.cfg``.

Two machines of one title on the same network, both with the row On, race each other: a game started on the second
while the first is still on ball 1 makes a duel, each screen shows who is ahead and by how much, and both name the
winner at the end. The machines find each other and talk by themselves (tools/spike2_emu/modes/sdk/duel.h); no computer
has to be on. It only reads the scores and draws over the game's screen, as Race your best does
(:mod:`.race_best`, whose reading of the game program it shares).
"""
import os
import unicodedata

from . import race_best as RB

KEY = "duel"
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 1 is Off
MENU_DEFAULT = 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Races another machine of this game on your network, live."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "duel.cfg"
#: the readout's letters, beside it
FONT_NAME = "duel.padgfx"
#: what a machine's name and the readout can say
CHARS = RB.CHARS
#: a machine's name on the other one's screen
NAME_MAX = 16
#: the project sidecar's key: ``{"name": "GARAGE"}``. Whether the row is on the card is the Service menu tab's tick
STAGED_KEY = "duel"
#: the Service menu tab's words for the row
WHERE = ("Lets two machines of the same game race each other over your network. Both screens show who is ahead during the "
         "game and name the winner at the end. Off by default: the operator turns it on in the menu.")


def offered(mfr):
    """Whether *mfr*'s current platform can duel."""
    # parity: Spike 2 first (PAD-2600). Another platform needs duel.h in its own runtime and a way to draw the lead
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") == "spike2"


def clean_name(text):
    """*text* as a machine's name the screens can show: capitals, digits, spaces and dots, at most :data:`NAME_MAX`."""
    out = ""
    for c in unicodedata.normalize("NFKD", str(text or "")).upper():
        if c in CHARS and c != ",":
            out += c
        elif c.isspace() or c in "-_/&+":
            out += " "
    return " ".join(out.split())[:NAME_MAX].strip()


def load_name(project):
    """This machine's name from the project's sidecar, "" when none was given."""
    from ...core import staged_changes
    if not project:
        return ""
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return ""
    return clean_name(raw.get("name")) if isinstance(raw, dict) else ""


def save_name(project, name):
    """Keep this machine's name; the one there was is returned."""
    from ...core import staged_changes
    was, name = load_name(project), clean_name(name)
    data = staged_changes.load(project)
    if name:
        data[STAGED_KEY] = {"name": name}
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


def facts(game_elf, prof):
    """``(title family, [duel.cfg's lines about this game program])``; ValueError, for the log, when it cannot duel.
    A Pro and a Premium/LE are one family: they may duel."""
    from . import mode_project as MP
    title, lines = RB.facts(game_elf, prof)
    return MP.title_family(title), lines


def cfg_text(row, family, lines, name="", only=False):
    """``duel.cfg``: *row* the menu row's address, *family* and *lines* from :func:`facts`, *name* this machine's.
    *only*: nothing else of ours is on the card, so it keeps Insider Connected."""
    name = clean_name(name)
    return "\n".join(["# Duel (PAD-2600), read by the mode runtime", "row 0x%08x" % row, "gfx " + FONT_NAME,
                      "family " + family, *(["name " + name] if name else []), *lines] + ["only"] * bool(only)) + "\n"


def write_font(path):
    """The readout's letters as the runtime's font set: the race's."""
    RB.write_font(path)
