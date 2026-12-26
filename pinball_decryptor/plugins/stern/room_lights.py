"""Room lights (PAD-2465) on a Stern Spike 2 or Spike 3 card: the machine tells the lights what to do from the card's
``scorefeed.cfg`` (:mod:`.score_feed`; the runtime is tools/spike2_emu/modes/sdk/room_lights.h). What the lights and
looks are is :mod:`...core.room_lights`; this module keeps them in the project and says how this game's jackpots are
known."""
import re

from ...core import room_lights as RL

#: words of an audit that counts something else than a jackpot scored (a mystery award that lights one, a champion)
_NOT_ONE = ("MYSTERY", "HIGHEST", "_LIT", "LIGHT", "VALUE", "CHAMP", "INCREASE")
#: the runtime's JACKPOT_IDS
IDS_MAX = 96
#: how many different "... JACKPOT!" lines say that this game writes its awards so
SHOUTS = 4

_PHRASE = re.compile(rb"[\x09\x0a\x20-\x7e]{7,120}")
_SHOUT = re.compile(r"^[^a-z_:]*JACKPOT!", re.S)
_PLAIN = re.compile(r"^[^a-z_:=]*JACKPOT$", re.S)
_VALUE = re.compile(r"%[-0-9.,]*l*[a-z]")


#: the settings are kept in the project
BY_TITLE = False


def game(project):
    """The title *project*'s cards are of (:func:`refusal` and :func:`moments` take it), or None."""
    from . import score_feed as SF
    return SF.project_title(project)


def name(prof):
    return getattr(prof, "label", "") or ""


def goes(_prof):
    """The left menu says it: Write puts it on the card."""
    return ""


def load(project):
    """The project's room lights, cleaned; the defaults when it has none."""
    if not project:
        return RL.default()
    from ...core import staged_changes
    try:
        return RL.clean(staged_changes.load(project).get(RL.STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: off
        return RL.default()


def save(project, rec):
    """Keep *rec*; one with nothing in it takes its record out of the project."""
    from ...core import staged_changes
    rec = RL.clean(rec)
    data = staged_changes.load(project)
    if rec == RL.default():
        data.pop(RL.STAGED_KEY, None)
    else:
        data[RL.STAGED_KEY] = rec
    staged_changes.save(project, data)
    return rec


def wanted(project):
    """The record when the card should drive a light, else None."""
    rec = load(project)
    return rec if RL.wanted(rec) else None


def how(rec):
    """What the card does, for the log and the Write's list."""
    names = [RL.title(l) for l in rec["lights"]]
    return "the machine itself tells %s what to do while a game is played" % (
        names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def jackpots(game_elf, port=None):
    """``(audit ids, words)``: the audits of this game that count a jackpot scored, and how its screen says one: ``"!"``
    (it writes "SHARK JACKPOT!"), ``"plain"`` (the line ends in the word; only looked at when hardly an audit counts one) or
    ``""``."""
    if not game_elf:
        return [], ""
    if isinstance(game_elf, (bytes, bytearray)):
        raw = bytes(game_elf)
    else:
        with open(game_elf, "rb") as f:
            raw = f.read()
    ids = []
    if port is None or "audit_add" in _sites(port):
        from . import stock_scan as S, stock_scan_c as SC
        try:
            got = SC.audit_ids(S.program(raw))[1]
        except Exception:                               # noqa: BLE001 - a build the reader cannot read
            got = {}
        ids = sorted(i for i, n in got.items() if n and "JACKPOT" in n and not any(w in n for w in _NOT_ONE))[:IDS_MAX]
    words = {_VALUE.sub("", m.group().decode("ascii")).strip() for m in _PHRASE.finditer(raw) if b"JACKPOT" in m.group()}
    if port is not None and "set_text" not in _sites(port):
        return ids, ""
    if sum(1 for w in words if _SHOUT.match(w)) >= SHOUTS:
        return ids, "!"
    return ids, "plain" if len(ids) < 3 and any(_PLAIN.match(w) for w in words) else ""


def _sites(port):
    port = getattr(port, "port", port)
    if isinstance(port, dict):
        return port.get("site", {})
    from . import mode_project as MP
    try:
        return MP.read_port(getattr(port, "path", port)).get("site", {})
    except Exception:                                   # noqa: BLE001 - say nothing is followed rather than fail a build
        return {}


def card_lines(rec, game_elf, port=None):
    """``scorefeed.cfg``'s lines: how a jackpot is known, then the lights (none for the live events alone)."""
    ids, words = jackpots(game_elf, port)
    out = []
    if ids:
        out.append("jackpot audit " + " ".join(str(i) for i in ids))
    if words:
        out.append("jackpot text" + (" !" if words == "!" else ""))
    return out + (RL.cfg_lines(rec) if rec else [])


#: games that neither count a jackpot in an audit nor write one on the screen
NO_JACKPOT = ("sword_of_rage",)


def refusal(prof):
    """Why *prof*'s cards cannot drive room lights, or ``""``. They need what the score feed needs of a game."""
    from . import score_feed as SF
    return SF.title_refusal(prof)


def moments(prof):
    """The moments of a game this title's runtime can tell apart."""
    return tuple(m[0] for m in RL.MOMENTS if m[0] != "jackpot" or prof is None or knows_jackpots(prof))


def knows_jackpots(prof):
    """Whether this game says anywhere that a jackpot was scored."""
    return not str(getattr(prof, "game_dir", "") or "").lower().startswith(NO_JACKPOT)
