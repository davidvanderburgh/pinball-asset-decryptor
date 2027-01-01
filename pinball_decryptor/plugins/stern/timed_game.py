"""PAD-2778: Timed game. The TIMED GAME row on a Stern Spike 2 card and the mode runtime's ``timedgame.cfg``.

A play option, not a mode: a TIMED GAME entry on the start menu, where every player gets the same minutes of play. A
drained ball comes straight back until the player's clock runs out, and the clock stops while no ball is in play. The
game's own rules play as usual. The clock is tools/spike2_emu/modes/sdk/timed_game.h; the minutes are the row's value
(2 to 15), so an operator can change them at the machine.
"""
import os

KEY = "timed_game"
MIN_MINUTES, MAX_MINUTES = 2, 15
START_MINUTES = 5
MENU_VALUES = MAX_MINUTES - MIN_MINUTES + 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Minutes each player gets in a timed game."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "timedgame.cfg"
#: the entry's name on the start menu until the map gives it another one
TITLE = "TIMED GAME"
#: what it is, under the entry's name on the start menu
LINE = "EVERY PLAYER GETS THE SAME MINUTES"
NO_TITLE = "The app cannot tell which game this project is for."
NO_PORT = "The app has no timed game for %s yet."
#: the Play options card's words: what it does, then what the card gets
TIP = ("Adds TIMED GAME to the start menu. Every player gets the same minutes of play. A drained ball comes straight "
       "back until the player's time is up, and the clock stops while no ball is in play.")
NOTE = ("TIMED GAME goes on the start menu, and the minutes can be changed in the machine's service menu. Timed games "
        "stay off Insider Connected and the game's high scores.")
#: the Service menu tab's words for the row
WHERE = ("Adds a timed game to the start menu. Every player gets the same minutes of play, and a drained ball comes "
         "straight back until they run out. The row sets the minutes, 2 to 15. It starts at 5. Timed games stay off "
         "Insider Connected and the game's high scores.")


def offered(mfr):
    """Whether *mfr*'s current platform has a timed game."""
    # parity: Spike 2 first (PAD-2778). Another platform needs timed_game.h's clock and ball serve in its own runtime
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") == "spike2"


def clean_minutes(value):
    """*value* as minutes in range; :data:`START_MINUTES` when it is not one."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return START_MINUTES
    return n if MIN_MINUTES <= n <= MAX_MINUTES else START_MINUTES


def load_minutes(project):
    """The minutes the row starts at: its starting value on the Service menu tab (none: :data:`START_MINUTES`)."""
    from . import service_menu as SM
    if not project:
        return START_MINUTES
    try:
        value = SM.load(project)["values"].get(KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: the usual minutes
        value = None
    return clean_minutes(value - 1 + MIN_MINUTES) if value else START_MINUTES


def wanted(project):
    """Whether the project's card gets a timed game: the TIMED GAME row is ticked."""
    from . import service_menu as SM
    try:
        return KEY in SM.on_keys(project)
    except Exception:                                   # noqa: BLE001 - unreadable: no rows
        return False


def project_title(project):
    """The profile of the card *project* was made from, or None."""
    from .clip_variants import project_title as _pt
    return _pt(project) if project else None


def port_ready(port):
    """Whether a parsed port (:func:`.mode_project.read_port`) names what the clock needs, as timed_game.h's tmg_arm asks:
    the game's own ball save, a way to end a player's turn, and the gate that holds a game off Insider Connected."""
    sites, data = port.get("site", {}), port.get("data", {})
    turn = (any(s.startswith("challenge_balls_at_") for s in sites) or "challenge_balls" in sites
            or ("coop_player_change" in sites and {"coop_player", "coop_players"} <= set(data)))
    return "multiball_serve" in sites and turn and {"agent_header", "agent_begin"} <= set(sites)


def title_refusal(prof):
    """Why *prof*'s game cannot have a timed game, or ``""``."""
    from . import mode_project as MP
    if prof is None:
        return NO_TITLE
    # parity: Spike 2 first (PAD-2778). Spike 3 needs the clock in its own start menu, which takes no new entry yet
    if getattr(prof, "arch", "arm") == "a64":
        return "A timed game is for Spike 2 cards."
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return NO_PORT % prof.label
    return "" if port_ready(port) else NO_PORT % prof.label


def on_card(project):
    """Whether *project*'s card has a timed game to start: :func:`wanted`, on a game that can have one."""
    try:
        return wanted(project) and not title_refusal(project_title(project))
    except Exception:                                   # noqa: BLE001 - no port: none
        return False


def row_default(minutes):
    """The row's first value as menu_settings counts it: from 1, so 2 minutes is 1."""
    return clean_minutes(minutes) - MIN_MINUTES + 1


def facts(game_elf):
    """What ``timedgame.cfg`` says about *game_elf*, the game program: ``{"buttons", "caption", "ball_line"}``. Each is
    empty when the program does not name it; the runtime then uses what its port says or leaves that way in out."""
    from . import mode_select, prolonged_comp, sound_modes
    from .coop_play import action_button
    out = {"buttons": [], "caption": None, "ball_line": None}
    try:
        buttons = list(sound_modes.flipper_buttons(game_elf))
        if len(buttons) == 2:
            buttons.append(action_button(game_elf))
        out["buttons"] = buttons
    except Exception:                                   # noqa: BLE001 - its switches cannot be read: no BALL line pick
        pass
    try:
        out["caption"] = prolonged_comp.card_lines(game_elf)[2]
    except Exception:                                   # noqa: BLE001 - no words for Standard in this program
        pass
    try:
        out["ball_line"] = mode_select.ball_line_of(game_elf)
    except Exception:                                   # noqa: BLE001 - its port may place the BALL line
        pass
    return out


def cfg_text(row, minutes, buttons=(), caption=None, ball_line=None):
    """``timedgame.cfg``: *row* the menu row's address (0: the game had no room for one, so *minutes* are the card's),
    and :func:`facts`' values."""
    lines = ["# Timed game (PAD-2778), read by the mode runtime", "row 0x%08x" % (int(row) & 0xffffffff),
             "minutes %d" % clean_minutes(minutes)]
    for name, switch in zip(("left", "right", "action"), buttons or ()):
        if switch is not None:
            lines.append("%s %d" % (name, int(switch)))
    if caption:
        lines.append("caption %d" % int(caption))
    if ball_line:
        lines += ["table 0x%08x" % int(ball_line[0]), "ball %d" % int(ball_line[1])]
    return "\n".join(lines) + "\n"


def write_cfg(work, row, minutes, game_elf=None):
    """:func:`cfg_text` in folder *work*; its path."""
    os.makedirs(work, exist_ok=True)
    path = os.path.join(work, CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(row, minutes, **(facts(game_elf) if game_elf else {})))
    return path
