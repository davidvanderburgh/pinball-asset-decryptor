"""The start menu's countdown (Simon, 2026-12-14; pad_mode_runtime.c "START MENU COUNTDOWN").

Simon: "Set the menu countdown 10-60 seconds, no OFF".

CHOOSE YOUR MODE OF PLAY (both flipper buttons in attract) waits ten seconds before it closes, counting down in its
corners and starting again at each flipper press. The Play options page sets how long, for the card (the project
sidecar's ``start_menu``: ``{"count": s}``), and the Service menu tab can add MENU COUNTDOWN (10 to 60 seconds, by 5)
so the operator can change it at the machine; the row starts at the project's value.

The countdown is the game's own code: it needs the game's port to name it (Godzilla LE 1.16 so far,
:func:`countdown_known`). Nothing else on the start menu changes.

Simon (2026-12-17: "This entire system should have an off facility. On by default"; "I don't see any harm in having a
service menu facility as well ... make it very clear that this will allow the operator to completely turn off all
custom code Start menus and restore standard Stern ones"): the custom start menus - everything PAD and co-op put on the
start menu - can be switched off for the card on the Start menu page (``{"menus": false}``), and the Service menu tab
can add CUSTOM START MENUS (Off / On, On by default) so the operator can switch them off at the machine. Off, the start
menu is the game's own as Stern made it.
"""
import os

#: the project sidecar's key: ``{"count": s}``
STAGED_KEY = "start_menu"
#: the runtime's file beside it on the card
CFG_NAME = "startmenu.cfg"
#: the service menu row (menu_settings.MENU_COUNTDOWN)
COUNT_KEY = "menu_countdown"
#: Simon (2026-12-17): the custom start menus' own row (menu_settings.CUSTOM_MENUS), Off / On, On by default
MENUS_KEY = "custom_menus"
ROW_KEYS = (COUNT_KEY, MENUS_KEY)

#: the countdown: the game's own, and the range the owner and the operator pick from
GAME_COUNT = 10
COUNT_MIN, COUNT_MAX, COUNT_STEP = 10, 60, 5
COUNT_VALUES = (COUNT_MAX - COUNT_MIN) // COUNT_STEP + 1

#: the help line on the machine (63 characters at most)
COUNT_HELP = "Seconds the start menu waits before it closes"
#: Simon's words (2026-12-17) for the custom start menus' row
MENUS_HELP = "This will disable all custom code start menus"

#: the port lines the countdown needs (pad_mode_runtime.c smc_arm)
PORT_SITES = ("start_menu_open", "start_menu_count", "start_menu_count_press")


def _clean(raw):
    raw = raw if isinstance(raw, dict) else {}
    menus = raw.get("menus") is not False                # Simon (2026-12-17): on unless switched off
    try:
        c = int(raw.get("count"))
    except (TypeError, ValueError):
        return {"count": None, "menus": menus}
    return {"count": c if COUNT_MIN <= c <= COUNT_MAX else None, "menus": menus}


def load(project):
    """The project's start menu settings: ``{"count": s or None, "menus": bool}`` (None: the game's own countdown;
    ``menus`` False: the custom start menus switched off for the card)."""
    if not project:
        return _clean(None)
    from ...core import staged_changes
    try:
        return _clean(staged_changes.load(project).get(STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: the game's own
        return _clean(None)


def save(project, count):
    """Set the countdown (*count* seconds, or None for the game's own); returns the settings now. A value out of range
    is refused (ValueError)."""
    from ...core import staged_changes
    if count is not None and not (COUNT_MIN <= int(count) <= COUNT_MAX):
        raise ValueError("The countdown is %d to %d seconds." % (COUNT_MIN, COUNT_MAX))
    data = staged_changes.load(project)
    _put(data, count=None if count is None else int(count))
    staged_changes.save(project, data)
    return load(project)


def _put(data, **changes):
    """*changes* into the sidecar *data*'s record, which goes when it holds nothing but the defaults."""
    now = _clean(data.get(STAGED_KEY))
    now.update(changes)
    rec = {}
    if now["count"] is not None:
        rec["count"] = now["count"]
    if not now["menus"]:
        rec["menus"] = False
    if rec:
        data[STAGED_KEY] = rec
    else:
        data.pop(STAGED_KEY, None)


def save_menus(project, on):
    """Simon (2026-12-17): switch the custom start menus on or off for the card; returns the settings now."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    _put(data, menus=bool(on))
    staged_changes.save(project, data)
    return load(project)


def wants(project):
    """Whether the project changes the countdown or switches the custom start menus off (the card then carries
    :data:`CFG_NAME`)."""
    got = load(project)
    return got["count"] is not None or not got["menus"]


def count_row_default(project):
    """MENU COUNTDOWN's first value, counted from 1 (10 s is 1): the project's countdown, else the game's 10."""
    c = load(project)["count"] or GAME_COUNT
    return (c - COUNT_MIN) // COUNT_STEP + 1


def cfg_text(settings, count_row=0, only=False, menus_row=0):
    """``startmenu.cfg``: *settings* as :func:`load` reads them, the rows' value words (0: no row), and ``only`` when
    the card has no modes (the runtime then arms this and nothing else). Simon (2026-12-17): ``menus off`` - the custom
    start menus switched off for the card; ``menus_row`` - CUSTOM START MENUS' row (0 Off: the game's own start menu)."""
    lines = []
    if settings.get("count") is not None:
        lines.append("count %d" % settings["count"])
    if count_row:
        lines.append("count_row 0x%08x" % (int(count_row) & 0xffffffff))
    if settings.get("menus") is False:
        lines.append("menus off")
    elif menus_row:
        lines.append("menus_row 0x%08x" % (int(menus_row) & 0xffffffff))
    if only:
        lines.append("only")
    return "".join(l + "\n" for l in lines)


def countdown_known(project):
    """Whether the project's game has a port that names the start menu's countdown (Godzilla LE 1.16 so far): the
    setting and its row change nothing on the others."""
    from . import coop_play as CP
    from . import mode_project as MP
    try:
        prof = CP.project_title(project)
        path = MP.port_path(prof) if prof else ""
        if not path or not os.path.isfile(path):
            return False
        with open(path, encoding="utf-8") as f:
            names = {ln.split()[1] for ln in f if ln.startswith("site ") and len(ln.split()) > 1}
    except Exception:                                   # noqa: BLE001 - no card or no port: not known
        return False
    return all(s in names for s in PORT_SITES)
