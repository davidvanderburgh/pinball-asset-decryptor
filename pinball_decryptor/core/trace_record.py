"""One game of a maker's input trace as a flight record (PAD-2490).

PAD's runtime on a Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American or Dutch Pinball machine writes
every game it plays to a text file, the input trace (tools/jjp_emu/jjp_trace.c, tools/spooky_emu/modes, tools/padvm/
pbtrace.h): each switch edge, the switches closed at the start, the ball ends and the scores. A Stern machine writes a
flight record (core/flight_record.py), and that is what the game history, Play statistics and the timeline read. So a
game of a trace becomes a flight record of its own here, on the PC, when it is collected (core/machine_history.py): no
machine needs anything new. ``machine_replay.games_in`` is the one parser of the trace.

What differs from a Stern record:

- These machines' switches have a number and no board. Number n sits at a made-up place, the same in every game:
  ``8 + m // 64``, bit ``m % 64``, with m = n % 3584 (:data:`PLACES`, every place Play statistics counts). Barrels of
  Fun's Bon Jovi numbers its switches from 1000 to 4015; no title's numbers are 3584 apart, so none share a place.
  The real number is in the SWMAP record.
- The switches' names travel in the record: a TEXT with tag ``N``, ``number=name`` a line. JJP's trace names them itself;
  the other makers' come from the port files beside the runtimes, when the game is collected.
- There are no coils and no faults.
"""
import functools
import glob
import json
import os
import re
import struct

from . import flight_record as FR
from . import machine_replay as MR

FIRST_NODE, NODES = 8, 56               # play_stats counts nodes 8..63
PLACES = NODES * 64
NAME_TAG = "N"
MAKER_TAG = "K"
_REC = struct.Struct("<IBBHII")
_ONE_EDGE = re.compile(r"([+-])(\d+)h?")
_SWSTATE = re.compile(r"^\[swstate\] (\d+) ms closed ?([\d,]*)")
_OVER_LINE = re.compile(rb"^\[trace\] \d+ ms game \d+ over[^\n]*\n", re.M)
_MODE_ON = re.compile(r"^(?:\[pad\] )?(.+?):? started \(", re.I)
_MODE_OFF = re.compile(r"^(?:\[pad\] )?(.+?):? ended \(", re.I)
#: the port files with each maker's switch names, under tools/
PORTS = {"spooky": "spooky_emu/modes/ports", "pb": "pb_modes/ports", "bof": "bof_emu/modes/ports",
         "ap": "proc_modes/ports", "dp": "proc_modes/ports"}
#: the rig's short key for a title (some traces say it) -> the port file's
_LONG = {v: k for k, v in MR.SPOOKY_PORT_KEYS.items()}


#: the titles as people write them, where the traces' key says less
TITLE_NAMES = {
    "legends_of_tera": "Looney Tunes", "halloween_78": "Halloween", "texas_chainsaw": "Texas Chainsaw Massacre",
    "scooby_doo": "Scooby-Doo", "rick_and_morty": "Rick and Morty", "alice_cooper": "Alice Cooper's Nightmare Castle",
    "abba": "ABBA", "bonjovi": "Bon Jovi", "winchester": "Winchester Mystery House",
    "labyrinth": "Jim Henson's Labyrinth", "big_lebowski": "The Big Lebowski", "aaiw": "Alice's Adventures in Wonderland",
    "bbq": "Barry-O's BBQ",
    "houdini": "Houdini", "legends_of_valhalla": "Legends of Valhalla",
}


def title_name(key):
    """A title's name, or '' when nothing better than its key is known."""
    if key in TITLE_NAMES:
        return TITLE_NAMES[key]
    from ..plugins.jjp.custom_modes import GAME_NAMES
    return GAME_NAMES.get(key, "")


def place(n):
    """Switch number *n*'s (node, bit) in the record."""
    m = n % PLACES
    return FIRST_NODE + m // 64, m % 64


def title_key(maker, key):
    """The one name of a title in every record: the port files'."""
    return _LONG.get(key, key) if maker == "spooky" else key


@functools.lru_cache(maxsize=64)
def port_names(maker, key, version=""):
    """``{switch number: name}`` from the title's port file (the version's own, else the newest), {} when none."""
    where = PORTS.get(maker)
    if not where:
        return {}
    tools = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
    found = sorted(glob.glob(os.path.join(tools, *where.split("/"), glob.escape(key) + "-*.json")))
    own = [p for p in found if os.path.basename(p) == "%s-%s.json" % (key, version)]
    for path in own or found[-1:]:
        try:
            with open(path, encoding="utf-8") as f:
                return {int(n): name for name, n in (json.load(f).get("switch_ids") or {}).items()}
        except (OSError, ValueError, AttributeError):
            return {}
    return {}


def _start_of(game):
    for line in game.lines:
        m = MR.START.match(line)
        if m:
            return m
    raise ValueError("a game without its start line")


def number_of(game):
    """The runtime's own count of the game (from 1 each time the game program starts)."""
    return int(_start_of(game).group(2))


def name_of(game, last):
    """The game's file name in the history folder; *last*: nothing comes after it, so it is still being played."""
    ending = "rec" if game.complete else "part" if last else "cut"
    return "%010d-%03d.%s" % (min(9999999999, max(0, game.started)), number_of(game) % 1000, ending)


def _maker_of(game):
    # games_in says "stern" for a start line that names no maker; only JJP's runtime writes such a trace here
    # parity: dispatch, a start line without a maker is Jersey Jack's here (the shared reader's default is Stern)
    return "jjp" if game.maker == "stern" else game.maker


def names_in(game):
    """``{switch number: name}`` for a game: the trace's own, else the title's port file."""
    own = {n: v[3] for n, v in MR.swmap_of(game).items() if v[3]}
    maker = _maker_of(game)
    return own or port_names(maker, title_key(maker, game.title), game.version)


def record_of(game):
    """The game as one flight record's bytes."""
    maker = _maker_of(game)
    key = title_key(maker, game.title)
    names = names_in(game)
    start = _start_of(game)
    low, high = int(start.group(6)), int(start.group(7))
    out = []
    events = []                                  # (ms, kind, ...) in the trace's order
    closed = None
    for line in game.lines:
        m = MR.EDGE.match(line)
        if m:
            for sign, n in _ONE_EDGE.findall(line[m.end():]):
                events.append((int(m.group(1)), "sw", int(n), sign == "+"))
            continue
        m = _SWSTATE.match(line)
        if m and closed is None:
            closed = {int(n) for n in m.group(2).split(",") if n}
            continue
        if MR.START.match(line):
            events.append((game.start_ms, "start"))
            continue
        m = MR.BALL.match(line)
        if m:
            events.append((int(m.group(1)), "ball", int(m.group(2)), int(m.group(3)),
                           [int(x) for x in m.group(4).split()[:4]]))
            continue
        m = MR.OVER.match(line)
        if m:
            events.append((int(m.group(1)), "over", [int(x) for x in m.group(4).split()[:4]]))
            continue
        m = MR.MODE_LINE.match(line)
        if m:
            for mark, pattern in ((8, _MODE_ON), (9, _MODE_OFF)):
                said = pattern.match(m.group(2))
                if said:
                    events.append((int(m.group(1)), "mode", mark, said.group(1)[:60]))
                    break
    base = min([e[0] for e in events] + [game.start_ms])

    def rec(ms, kind, node, rid, a=0, b=0):
        out.append(_REC.pack(max(0, ms - base) & 0xFFFFFFFF, kind, node, rid & 0xFFFF, a & 0xFFFFFFFF, b & 0xFFFFFFFF))

    def text(tag, words, ms=base):
        raw = words.encode("utf-8")
        for i in range(0, max(1, len(raw)), 8):
            rec(ms, FR.TEXT, ord(tag), i // 8, *struct.unpack("<II", raw[i:i + 8].ljust(8, b"\0")))

    # everything the switches need: the ones the title names, the range the runtime polls, the ones that moved
    at_start = closed or set()
    ids = set(names) | set(range(low, min(high, low + PLACES - 1) + 1)) | at_start
    ids |= {e[2] for e in events if e[1] == "sw"}
    # the switches closed when the record opens: the list is of the start, so the edges before it are undone
    first = set(at_start)
    lead = [e for e in events[:next((i for i, e in enumerate(events) if e[1] == "start"), 0)] if e[1] == "sw"]
    for _ms, _k, n, down in reversed(lead):
        (first.discard if down else first.add)(n)

    rec(base, FR.SESSION, FR.FORMAT, 0, FR.MAGIC, max(0, game.started - (game.start_ms - base) // 1000))
    text("V", "PAD input trace")
    text("E", "/pad/%s/game" % key)
    text("G", "%s %s" % (key, game.version or "?"))
    text(MAKER_TAG, maker)
    if names:
        text(NAME_TAG, "\n".join("%d=%s" % (n, " ".join(str(names[n]).split())) for n in sorted(names)))
    state = {}
    for n in sorted(ids):
        node, bit = place(n)
        rec(base, FR.SWMAP, node, n, bit | 4 << 8)
        state[node] = state.get(node, 0) | (1 << bit if n in first else 0)
    for node, bits in sorted(state.items()):
        rec(base, FR.SWSTATE, node, 0, bits & 0xFFFFFFFF, bits >> 32)

    def scores(ms, values):
        for p, v in enumerate(values, 1):
            rec(ms, FR.SCORE, p, 0, v & 0xFFFFFFFF, v >> 32 & 0xFFFFFFFF)

    for e in events:
        ms, what = e[0], e[1]
        stamp = ms if 0 < ms < 1 << 32 else 0
        if what == "sw":
            node, bit = place(e[2])
            rec(ms, FR.SWITCH, node, bit, int(e[3]))
        elif what == "start":
            for n in sorted(at_start):
                rec(ms, FR.SWID, 0, n, 1)
            rec(ms, FR.MARK, FR.MARK_GAME_START, number_of(game), max(0, game.started), stamp)
        elif what == "ball":
            scores(ms, e[4])
            rec(ms, FR.MARK, FR.MARK_BALL_END, e[2], max(0, e[3]), stamp)
        elif what == "over":
            scores(ms, e[2])
            rec(ms, FR.MARK, FR.MARK_GAME_OVER, 0, 0, stamp)
        else:
            text("M", e[3], ms)
            rec(ms, FR.MARK, e[2], 0, 0, stamp)
    return b"".join(out)


def names_of(session):
    """``{(node, bit): name}`` the record carries, {} on a Stern one."""
    out = {}
    for line in session.texts.get(NAME_TAG, "").split("\n"):
        n, eq, name = line.partition("=")
        name = plain_name(name) if eq and n.isdigit() else ""
        if name:
            out[place(int(n))] = name
    return out


#: a word break people hear in a name a program wrote in one piece: "leftRampOpto", "trough7", "bowlingEOSL"
_BREAKS = re.compile(r"(?<=[a-z])(?=[A-Z0-9])|(?<=EOS)(?=[LR]\b)|(?<=[A-Z])(?=[A-Z][a-z])|"
                     r"(?<=sling)(?=[lr]\b)|(?<=trough)(?=jam)|(?<=launch)(?=button)")
_CAPITALS = {"eos", "vuk", "ufo", "tv"}
_NAMELESS = re.compile(r"^((sd|tbd|sw|switch|nc|x)?[ _-]*\d*|unused.*|not used.*|null.*|none|spare.*|undefined.*)$", re.I)
#: the cabinet's and the coin door's own switches, whose names say no more than that
_CABINET = re.compile(r"^(up|down|enter|menu .*|escape|esc|exit|back|cancel|menu|plus|minus|start|shooter|interlock|tilt|"
                      r"launch|launch (ball|button)|auto ?launch.*|.* ramp (up|down)|action|volume.*|service.*|coin.*|.* coin|bill.*|power.*|door.*|.* door|memory.*|night.*|"
                      r"flipper.*|.* flipper|left action|right action|.*headphone.*|.*bookcase.*|.*key ?pad.*|.*dummy.*|.* error|.* in progress)$", re.I)


def plain_name(name):
    """A switch's name in words: ``left_ramp_make`` and ``leftRampMade`` are "Left Ramp Made"; '' for a name that says
    nothing (``SD51``, ``not used``)."""
    text = " ".join(name.replace("_", " ").split())
    if _NAMELESS.match(text):
        return ""
    if " " in name.strip():
        return text                                 # written by a person already
    words = " ".join(_BREAKS.sub(" ", text).split()).split(" ")
    if words[-1].lower() == "make":
        words[-1] = "made"
    return " ".join(w.upper() if w.lower() in _CAPITALS else w if w.isupper() else w[:1].upper() + w[1:] for w in words)


def playfield_names(names):
    """*names* without the buttons and coin door switches: a record of these makers does not say which board a switch
    is on, so its name has to."""
    return {k: v for k, v in names.items() if not _CABINET.match(v)}


def label_of(node, bit):
    """What a switch without a name is called: its number (Bon Jovi's highest numbers aside, which all have names)."""
    return "Switch %d" % ((node - FIRST_NODE) * 64 + bit)


def maker_of(session):
    """The maker the record says it is from, '' on a Stern one."""
    return session.texts.get(MAKER_TAG, "")


def split(data, live=True):
    """``([(file name, record bytes)], how many bytes of *data* are done with)``: the games of a piece of a trace file, in
    order. What follows the last finished game is not done with: it is read again next time. *live*: the file is
    being written now, so an unfinished last game is still being played."""
    data = data[:data.rfind(b"\n") + 1]          # a line still being written waits
    done = 0
    for m in _OVER_LINE.finditer(data):
        done = m.end()
    games = MR.games_in(data.replace(b"\0", b"").decode("utf-8", "replace"))   # NULs: a power cut's
    return [(name_of(g, live and i == len(games) - 1), record_of(g)) for i, g in enumerate(games)], done
