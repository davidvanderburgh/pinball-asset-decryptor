"""Room lights (PAD-2465) on a Stern Spike 2 or Spike 3 card: the machine tells the lights what to do from the card's
``scorefeed.cfg`` (:mod:`.score_feed`; the runtime is tools/spike2_emu/modes/sdk/room_lights.h). What the lights and
looks are is :mod:`...core.room_lights`; this module keeps them in the project and says how this game's jackpots are
known."""
import re
import struct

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


def _read(game_elf):
    if isinstance(game_elf, (bytes, bytearray)):
        return bytes(game_elf)
    with open(game_elf, "rb") as f:
        return f.read()


def _audits(raw):
    """``{id: name}`` of the program's audits; empty for a build the reader cannot read."""
    from . import stock_scan as S, stock_scan_c as SC
    try:
        return SC.audit_ids(S.program(raw))[1]
    except Exception:                                   # noqa: BLE001 - as said
        return {}


#: the opening of a 64-bit program's text setter, ``set_text(text, const std::string &)``: the same instructions in every
#: Spike 3 game, but for the places and offsets :func:`_shape` leaves out (Star Wars ELG 1.10 0x4ca610, Fallout LE 0.83
#: 0x9d1d60, Pokemon LE 0.87 0x93f1e0, Walking Dead Remastered LE 0.92 0x5ab470, ...: one place in each)
_SET_TEXT = ("a9bc7bfd addi a9025bf5 addi a90153f3 aa0003f3 aa1503e0 aa0103f4 bl cb1 ldst3e5 addi ldst3e5 eb00005f bc0 aa1403e1 "
             "aa1603e0 ldst3e4 bl ldst3e5 addi ldste4 ldst3e5 eb1402df bc0 aa1603f3 aa1303e1 f8410420 eb01001f bc0").split()


def _shape(w):
    """An A64 instruction without what moves between builds: a branch's or an address's distance, an offset."""
    if w & 0x9F000000 == 0x90000000:
        return "adrp"
    if w & 0x7C000000 == 0x14000000:
        return "bl" if w >> 31 else "b"
    if w & 0xFF000010 == 0x54000000:
        return "bc%x" % (w & 15)
    if w & 0x7E000000 == 0x34000000:
        return "cb%x" % (w >> 24 & 1)
    if w & 0x7E000000 == 0x36000000:
        return "tb"
    if w & 0x3B000000 == 0x39000000:
        return "ldst%x" % (w >> 22)
    if w & 0x1F000000 == 0x11000000:
        return "addi"
    return "%08x" % w


def text_setter(raw):
    """``(address, first word, second word)`` of a 64-bit program's text setter, or None: a 32-bit program, or not exactly
    one place that reads like it."""
    if raw[:5] != b"\x7fELF\x02":
        return None
    n, first, at, hits = len(_SET_TEXT), struct.pack("<I", int(_SET_TEXT[0], 16)), -1, []
    while True:
        at = raw.find(first, at + 1)
        if at < 0:
            break
        if at % 4 == 0 and at + 4 * n <= len(raw) and [_shape(w) for w in struct.unpack_from("<%dI" % n, raw, at)] == _SET_TEXT:
            hits.append(at)
    if len(hits) != 1:
        return None
    phoff, count = struct.unpack_from("<Q", raw, 32)[0], struct.unpack_from("<H", raw, 56)[0]
    for i in range(count):
        kind, _fl, off, va, _pa, size = struct.unpack_from("<IIQQQQ", raw, phoff + 56 * i)
        if kind == 1 and off <= hits[0] < off + size:
            return (va + hits[0] - off,) + struct.unpack_from("<2I", raw, hits[0])
    return None


def tilt_audit(raw):
    """The id of the audit that counts the program's tilts, or None."""
    return next((i for i, n in sorted(_audits(raw).items()) if n == "AUD_TOTAL_TILTS"), None)


def jackpots(game_elf, port=None):
    """``(audit ids, words)``: the audits of this game that count a jackpot scored, and how its screen says one: ``"!"``
    (it writes "SHARK JACKPOT!"), ``"plain"`` (the line ends in the word; only looked at when hardly an audit counts one) or
    ``""``."""
    if not game_elf:
        return [], ""
    raw = _read(game_elf)
    ids = []
    if port is None or "audit_add" in _sites(port):
        got = _audits(raw)
        ids = sorted(i for i, n in got.items() if n and "JACKPOT" in n and not any(w in n for w in _NOT_ONE))[:IDS_MAX]
    words = {_VALUE.sub("", m.group().decode("ascii")).strip() for m in _PHRASE.finditer(raw) if b"JACKPOT" in m.group()}
    if port is not None and "set_text" not in _sites(port) and not text_setter(raw):
        return ids, ""
    if sum(1 for w in words if _SHOUT.match(w)) >= SHOUTS:
        return ids, "!"
    return ids, "plain" if len(ids) < 3 and any(_PLAIN.match(w) for w in words) else ""


def _events(port):
    return {e[0] for e in _sites(port, "event")}


def _sites(port, kind="site"):
    port = getattr(port, "port", port)
    if isinstance(port, dict):
        return port.get(kind, {})
    from . import mode_project as MP
    try:
        return MP.read_port(getattr(port, "path", port)).get(kind, {})
    except Exception:                                   # noqa: BLE001 - say nothing is followed rather than fail a build
        return {}


def card_lines(rec, game_elf, port=None):
    """``scorefeed.cfg``'s lines: how a jackpot and a tilt are known, then the lights (none for the live events alone)."""
    ids, words = jackpots(game_elf, port)
    out = []
    if ids:
        out.append("jackpot audit " + " ".join(str(i) for i in ids))
    if words:
        line = "jackpot text" + (" !" if words == "!" else "")
        if port is not None and "set_text" not in _sites(port):         # Spike 3: read off this very program
            line += " at 0x%x 0x%08x 0x%08x" % text_setter(_read(game_elf))
        out.append(line)
    if rec and game_elf and port is not None and "tilt" not in _events(port) and "audit_add" in _sites(port):
        tilts = tilt_audit(_read(game_elf))             # no tilt event on the port: the game's own count of them
        if tilts is not None:
            out.append("tilt audit %d" % tilts)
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
