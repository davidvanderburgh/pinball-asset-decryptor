"""PAD-2700: the playfield's lamps while a Spike 1 game asks "Send scores?" and the players' initials
(tools/padvm/s1/s1_initials.h): a fire, or another effect of the owner's pick, in a color and at a speed.

The lamps are the game program's own light table, so a program version PAD has no port of works too. Its flashers stay
out: they are made for short bursts, and the page can be up for minutes. So do Start and the other cabinet buttons, which
show what the game wants, and the backbox's lamps (Tilt, Game Over, the match)."""
import importlib.util
import os
import re

from ...core import initials_lights as _L, staged_changes
from ...core.initials_lights import (COLOR_TIP, DEFAULT, EFFECTS, FIELDS, LABEL, NONE, SPEED_TIP, SPEEDS, TIP,  # noqa: F401
                                     LightsError)

_NOT_OURS = re.compile(r"(^|_)fl(_|$)|flash|flood|spot|(^|_)(start|tournament|lockdown|topper|back_?panel|tilt|game_over|"
                       r"match|ball_in_play|high_score|cabinet|credits?|coin)(_|$)")


# ---- the choice, kept beside the feed's tick -------------------------------------------------------------------------
def _raw(project):
    from . import score_feed as SF
    if not project:
        return {}
    try:
        raw = staged_changes.load(project).get(SF.STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: as it comes
        return {}
    return _L.clean(raw.get("lights") if isinstance(raw, dict) else None)


def choice(project):
    """``{effect, color, speed}``; what is not picked, or is not one of ours, as it comes."""
    return dict(DEFAULT, **_raw(project))


def choose(project, field, value):
    """Keep *value* for *field* (:data:`FIELDS`)."""
    from . import score_feed as SF
    lights = _L.picked(_raw(project), field, value)
    data = staged_changes.load(project)
    raw = data.get(SF.STAGED_KEY) if isinstance(data.get(SF.STAGED_KEY), dict) else {}
    raw = dict(raw, lights=lights)
    if not lights:
        raw.pop("lights")
    raw.setdefault("on", False)
    raw.setdefault("url", "")
    data[SF.STAGED_KEY] = raw
    staged_changes.save(project, data)


def _effect(project):
    return _L.effect(choice(project))


def row(project):
    """The Network tab's row."""
    return _L.row(choice(project))


def shown(project, field):
    """The pick of *field* in words, for the log and the history."""
    return _L.shown(choice(project), field)


def said(project):
    """What a Write says of the lights: ``"fire on the playfield lights"``, or ``""`` for none."""
    return _L.said(choice(project))


# ---- the game's lamps ------------------------------------------------------------------------------------------------
def _modes_tool():
    from . import spike1_video_modes as S1V
    spec = importlib.util.spec_from_file_location("pad_mks1modes_lights", os.path.join(S1V.S1_DIR, "mks1modes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lamps(raw):
    """The light table numbers of the playfield lamps of the game program *raw*: ``[(number, name)]``. An LED that
    several entries name, as Game of Thrones' extra ball does, is taken once."""
    tool = _modes_tool()
    elf = tool.s1elf()._Elf(raw)
    if "light_table_data" not in elf.syms:
        return []
    base, out, taken, ours = elf.syms["light_table_data"], [], set(), []
    for name, (n, _word, kind) in tool._lights(elf, tool._rev(elf)).items():
        at = elf.read_u32(base + 8 * n)
        count = {1: 1, 2: 3, 3: 1, 4: 1}.get(kind, 0)
        leds = {int.from_bytes(elf.read_vaddr(at + 2 * k, 2), "little") for k in range(count)}
        if _NOT_OURS.search(name):
            taken |= leds
        elif leds:
            ours.append((n, name, leds))
    for n, name, leds in ours:
        if not leds & taken:
            taken |= leds
            out.append((n, name))
    return out


#: the program's calls the lights need: the table, and an LED's level and its hand-back
_NEED = ("_Z25sys_light_table_get_entryh", "_Z24sys_led_set_leda_requesttP11led_layer_shhh",
         "_Z25sys_led_set_alpha_requesttP11led_layer_sh")
_ALLOC = "_Z19sys_led_layer_alloc"


def defines(project, raw, log=None):
    """The ``S1_INI_SHOW...`` lines of the build's ``s1_data.h`` for the game program *raw*; ``""`` for no lights."""
    say = log or (lambda *a, **k: None)
    effect, got = _effect(project), choice(project)
    if not effect[2]:
        say("Initials page: no playfield lights.", "info")
        return ""
    try:
        elf = _modes_tool().s1elf()._Elf(raw)
        found = lamps(raw) if all(n in elf.syms for n in _NEED) and any(n.startswith(_ALLOC) for n in elf.syms) else []
    except Exception as e:                              # noqa: BLE001 - the page works without them
        say("Initials page: this game's light list could not be read (%s)." % e, "warning")
        found = []
    if not found:
        say("Initials page: this game program's lights are not ones PAD can use, so they stay as they are.", "warning")
        return ""
    say("Initials page: %s, %d lamps." % (said(project), len(found)), "info")
    return "\n".join(["#define S1_INI_SHOW %d" % effect[2], "#define S1_INI_SHOW_RGB 0x%s" % got["color"][1:].upper(),
                      "#define S1_INI_SHOW_SPEED %d" % next(s[2] for s in SPEEDS if s[0] == got["speed"]),
                      "#define S1_INI_SHOW_LAMPS {%s}" % ",".join(str(n) for n, _name in found)]) + "\n"
