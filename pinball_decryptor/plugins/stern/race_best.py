"""PAD-2461: Race your best. The RACE YOUR BEST row on a Stern Spike 2 or (PAD-2531) Spike 3 card, and the mode runtime's ``race.cfg``.

With the row On the runtime (pad_mode_runtime.c "race your best") keeps the best game played on the machine, ball by
ball, and in each later game shows how far ahead of or behind it the player is: at the end of every ball and at game
over. A better game takes its place. It only reads the scores and draws over the game's screen, so a card with nothing
else of ours keeps Insider Connected.
"""
import os

KEY = "race_best"
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 1 is Off
MENU_DEFAULT = 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Shows how far ahead of or behind your best game you are."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "race.cfg"
#: the readout's letters, beside it
FONT_NAME = "race.padgfx"
#: the Service menu tab's words for the row
WHERE = ("Shows how far ahead of or behind the machine's best game you are, at the end of each ball and at game over. A "
         "better game becomes the new best. Off by default: the operator turns it on in the menu.")

#: the letters' height in pixels: the size the big line is drawn at, so it is never stretched
FONT_PX = 50
#: what the readout can say: capitals, digits and the score's comma
CHARS = " ,.0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

#: the port's addresses the race reads
PORT_DATA = ("cur_player",)


def offered(mfr):
    """Whether *mfr*'s current platform can have the race."""
    # parity: it needs the mode runtime, the game's scores and ball in play, and an operator menu PAD can add a row to
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


def facts(game_elf, prof):
    """``(title, [race.cfg's lines about this game program])`` of the Spike 2 or
    Spike 3 program *game_elf* (bytes) and its title's
    profile *prof*; ValueError, for the log, when the race cannot run on it."""
    from . import cabinet_buttons as CB
    from . import mode_project as MP
    from . import score_feed as SF
    if prof is None:
        raise ValueError("the app does not know this title")
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        port = None
    if not SF.port_ok(port) or any(k not in port.get("data", {}) for k in PORT_DATA):
        raise ValueError("the app does not know where %s keeps its scores" % prof.label)
    players = SF.players_line(game_elf, SF.port_player(prof))
    if not players:
        raise ValueError("the ball in play was not found in this game's program")
    try:
        start = CB.switch_ids(game_elf).get("start", 0)
    except Exception:                                   # noqa: BLE001 - no Start switch: a held Start is not noticed
        start = 0
    # the title without its version: a game update keeps the machine's best game
    return prof.game_dir, [players] + SF.type_lines(game_elf) + (["start %d" % start] if start else [])


def refusal(game_elf, prof):
    """Why the race cannot run on the game program *game_elf*, "" when it can."""
    try:
        facts(game_elf, prof)
    except ValueError as e:
        return str(e)
    return ""


def cfg_text(row, title, lines, only=False):
    """``race.cfg``: *row* the menu row's address, *title* the best game's file name, *lines* from :func:`facts`.
    *only*: nothing else of ours is on the card, so it keeps Insider Connected."""
    return "\n".join(["# Race your best (PAD-2461), read by the mode runtime", "row 0x%08x" % row, "gfx " + FONT_NAME,
                      "title " + title, *lines] + ["only"] * bool(only)) + "\n"


def write_font(path):
    """The readout's letters as the runtime's font set: this computer's bold sans, or Pillow's own face."""
    from . import gfx_set as G
    from . import video_mode_build as VMB
    err = None
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            G.write(path, [], fonts=[G.ttf_font(face, FONT_PX, chars=CHARS, name="race")])
            return
        except Exception as e:                          # noqa: BLE001 - a face Pillow cannot read: the next one
            err = e
    raise RuntimeError("the race's letters could not be made (%s)" % err)


def write(folder, row, title, lines, only=False):
    """``race.cfg`` with its letters beside it in *folder*: the cfg's path. RuntimeError when no letters could be made."""
    folder = str(folder)
    os.makedirs(folder, exist_ok=True)
    write_font(os.path.join(folder, FONT_NAME))
    path = os.path.join(folder, CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(row, title, lines, only))
    return path
