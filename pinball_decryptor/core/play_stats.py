"""Play statistics of one machine: shots made and missed, game and ball lengths, scores (PAD-2341).

The flight recorder keeps every switch of every game (core/flight_record.py) and this computer holds the files
(core/machine_history.py); this module adds them up.  Nothing on the machine says "shot": it is worked out from the
switches and their names.

- A **visit** is one ball at one switch: closes less than :data:`VISIT_MS` apart are one visit (a scoop bounces, a
  spinner turns many times).  A spinner's closes are kept too, as its spins.
- A **shot** is a playfield switch that a player aims at (:func:`shot_map`).  Where a shot has one switch at its
  entrance and one where it is made ("Left Ramp Enter", "Left Ramp Exit"), an entrance visit without a made one is a
  **miss**.  Any other shot has no switch that sees a miss, so its misses are ``None``: never guessed.
- Entrance and made visits are matched one to one, oldest first (:func:`match`), so a miss and a second try straight
  after, and two balls up one ramp, both come out right.  A made visit just BEFORE the entrance is a ball coming back
  out of a loop shot from its other end, which is no miss.

- **Who** played: the runtime names a player by their Insider login, by the initials they entered for a high score or by
  the name typed for them on the phone page (``MARK_PLAYER``).  Each switch, ball and score belongs to the player who was
  up.  Initials seen in the same seat as a login are that login's in every other game too, and so are initials that only
  ever went with one typed name, and it with them.  The owner can give anyone a name, or say who played a game; that is
  kept in ``players.json``, on this computer only.

The numbers of each game are kept in ``play_stats.json`` beside the history's index, so the page opens without
reading the games again.  Nothing here is particular to a maker: any machine whose games are flight records reads.
The games of the makers other than Stern carry their switches' names themselves (core/trace_record.py); the cache keeps
each set of names once, under ``own``.
"""
from __future__ import annotations

import collections
import functools
import hashlib
import json
import logging
import os
import re
import time

from . import flight_record as FR
from . import machine_history as MH
from . import trace_history
from . import trace_record as TR
from .atomic_file import write_text_atomic

log = logging.getLogger(__name__)

CACHE = MH.PLAY_STATS
#: raise it when the counting changes: every game is then counted again
VERSION = 3
VISIT_MS = 1000
MADE_WITHIN_MS = 3000
BACK_WITHIN_MS = 1000
#: a shot entered this often and never once made has a switch that doesn't work, not an unlucky player
DEAD_TRIES = 20
#: the first node board of the playfield; lower ones are the cabinet's and the CPU's
FIRST_BOARD = 8
SPANS = (("all", "All games"), ("month", "Last 30 days"), ("ten", "Last 10 games"))
NAMES_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "shot_switches.json")

# ---- which switches are shots ------------------------------------------------------------------------------------

_SHORT = {"L": "LEFT", "LT": "LEFT", "LFT": "LEFT", "R": "RIGHT", "RT": "RIGHT", "RGT": "RIGHT", "CENT": "CENTER",
          "CTR": "CENTER", "CNTR": "CENTER", "BOT": "BOTTOM", "TGT": "TARGET", "TARG": "TARGET", "FLIP": "FLIPPER"}
_DROP = {"OPTO", "SW", "SWITCH"}
_ENTER = {"ENTER", "ENTRY", "ENTRANCE"}
_MADE = {"MADE", "EXIT"}
#: a name with one of these is never the ball at a place: a mechanism's own sensors, buttons, made-up switches
_NOT_BALL = re.compile(r"\b(VIRTUAL|VIRT|EOS|BUTTON|BTN|TROUGH|JAM|STEPPER|RESET|COIN|STATUS|SENSOR|ACCELERATOR|REFLEX|"
                       r"AWAY|HOME|STACK|ENCODER|POSITION|POS|JAW|BALL SENSE|FORK RAMP|DISC SCOOP|MARKER DN|TILT|"
                       r"DOOR(?! TARGET)|TOPPER|LATCH|LID|STOPPER|TOP POST|DIVERTER|UNUSED|NOT USED|SPARE|KNOCKER|START|SERVICE|DIP)\b|\d%|\?|(?<!TARGET )\bMOTOR\b")
#: ...and one with these isn't either, unless it names a place too ("Up Pf Ramp Made", "Down 3 Bank-Center")
_MOVES = re.compile(r"\b(UP|DOWN|MID|OPEN|CLOSED?|FLIPPER|FLIP|INDEX)\b")
_PLACE = re.compile(r"\b(RAMP|TARGET|TGT|ORBIT|LOOP|SCOOP|SPINNER|LANE|PF|BANK|DROP|SAUCER|HOLE)\b")
#: the ball is there, but nobody aims at it: counted on the heat map, never as a shot
_NOT_SHOT = re.compile(r"\b(SLINGSHOT|SLING|OUTLANE|OUT LANE|RETURN|INLANE|SHOOTER|PLUNGER|BUMPER|"
                       r"VUK EXIT|U/P EXIT|DRAIN|MAG|MAGNET|POP|POPS|JETS?(?! FIGHTER)|10 ?PT|10 POINT)\b")
_TARGET = re.compile(r"\b(TARGET|TGT)\b")
_ROUTE = {"RAMP", "ORBIT", "LOOP", "SCOOP", "LANE", "SPINNER", "SUBWAY"}


def _words(name):
    return [_SHORT.get(w, w) for w in re.split(r"[^A-Z0-9]+", name.upper().replace("'", "")) if w]


def is_ball(node, name):
    """Whether a switch sees the ball on the playfield."""
    if not FIRST_BOARD <= node < FR.SPI_NODE:
        return False
    up = name.upper()
    return not _NOT_BALL.search(up) and (not _MOVES.search(up) or bool(_PLACE.search(up)))


def is_shot(node, name):
    """Whether it is a place a player aims at."""
    up = name.upper()
    return is_ball(node, name) and (not _NOT_SHOT.search(up) or bool(_TARGET.search(up)))


#: kept in capitals when an all-capitals name is written normally
_CAPS = {"VUK", "UFO", "TV", "DR", "DP", "PF", "DB5", "PT", "JP"}


def _said(name):
    """A switch's name as a person writes it: "LEFT RAMP OPTO" is "Left Ramp"; mixed case is left alone."""
    text = re.sub(r"\s+", " ", re.sub(r"\b(OPTO|SWITCH|SW)\b(-(?=\w))?", "", name, flags=re.I)).strip(" -")
    if not name.isupper():
        return text
    # a lit letter's word, "(B)ATTLE" or "B(A)TTLE", stays in capitals; "TARGET-LEFT" is "Target-Left"
    return " ".join(w if re.search(r"\(\w\)", w) else
                    re.sub(r"[A-Z]+", lambda m: m[0] if m[0] in _CAPS else m[0].capitalize(), w)
                    for w in text.split(" "))


def shot_map(names, own=False):
    """The shots among a title's switches (``{(node, bit): name}``): ``[{'name', 'made', 'enter', 'spinner'}]``,
    *made* and *enter* being ``(node, bit)`` or None, by name.  A shot with both can be missed."""
    ends = collections.defaultdict(lambda: ([], []))       # the words both ends share -> (entrances, made)
    plain = []
    for key, name in sorted(names.items()):
        if not is_shot(key[0], name):
            continue
        words = _words(name)
        base = frozenset(w for w in words if w not in _ENTER | _MADE | _DROP)
        enter, made = _ENTER & set(words), _MADE & set(words)
        if base and bool(enter) != bool(made):
            ends[base][0 if enter else 1].append(key)
        else:
            plain.append(key)
    out = []

    def add(name, made, enter):
        out.append({"name": name, "made": made, "enter": enter, "spinner": "SPINNER" in name.upper()})
    for base, (enter, made) in ends.items():
        if len(enter) == 1 and len(made) == 1:
            words = [w for w in _words(names[enter[0]]) if w in base]
            add(_said(" ".join(words)), made[0], enter[0])
            continue
        for key in enter:
            add(_said(names[key]), None, key)
        for key in made:
            # "Left Ramp Exit" alone is the left ramp; "Mecha Exit Top" keeps its name, or nobody knows what it is
            short = _said(re.sub(r"\b(MADE|EXIT)\b", "", names[key], flags=re.I))
            add(short if base & _ROUTE else _said(names[key]), key, None)
    for key in plain:
        add(_said(names[key]), key, None)
    seen = collections.Counter(s["name"] for s in out)
    for s in out:                                          # "Outer Loop" and "Outer Loop Exit" are two switches
        if seen[s["name"]] > 1 and not (s["made"] and s["enter"]):
            s["name"] = _said(names[s["made"] or s["enter"]])
    seen = collections.Counter(s["name"] for s in out)
    for s in out:
        if seen[s["name"]] > 1:
            key = s["made"] or s["enter"]
            s["name"] = "%s (%s)" % (s["name"], TR.label_of(*key).lower() if own else
                                     "%s bit %d" % (FR.board(key[0]), key[1]))
    return sorted(out, key=lambda s: s["name"].lower())


@functools.lru_cache(maxsize=1)
def _shipped():
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            return json.load(f)["titles"]
    except (OSError, ValueError, KeyError):
        return {}


#: games whose name in the recordings says less than their own
_TITLES = {"avengers_infinity": "Avengers: Infinity Quest", "dungeons_and_dragons": "Dungeons & Dragons",
           "elvira3": "Elvira's House of Horrors", "guardians": "Guardians of the Galaxy",
           "james_bond": "James Bond 007", "james_bond_60th": "James Bond 007 60th Anniversary",
           "mando": "The Mandalorian", "metallica_spike": "Metallica", "munsters": "The Munsters",
           "star_wars_elg": "Star Wars Home Edition", "sword_of_rage": "Black Knight: Sword of Rage",
           "turtles": "Teenage Mutant Ninja Turtles", "uncanny_xmen": "The Uncanny X-Men", "beatles": "The Beatles",
           "ac_dc_remastered": "AC/DC Remastered", "transformers_mtmte": "Transformers"}


def title_name(title):
    """*title* (``godzilla_le``) as people write it: ``Godzilla LE``."""
    own = TR.title_name(title)
    if own:
        return own
    game, _, edition = title.rpartition("_")
    if edition not in ("le", "pro") or not game:
        game, edition = title, ""
    name = _TITLES.get(game) or " ".join(w.capitalize() for w in game.split("_"))
    return " ".join([name] + {"le": ["LE"], "pro": ["Pro"]}.get(edition, []))


def switch_names(title):
    """*title*'s playfield switch names ``{(node, bit): name}``.  The app's own list first: it is there without the
    emulator, and at once.  A title it lacks is asked of the emulator's tables."""
    got = _shipped().get(title)
    if got:
        return {tuple(int(x) for x in k.split("/")): v for k, v in got.items()}
    from . import game_timeline
    try:
        return {k: v for k, v in game_timeline.names_for(title)["switch"].items() if k[0] >= FIRST_BOARD}
    except Exception:                                      # noqa: BLE001 - names are a nicety
        return {}


# ---- counting one game -------------------------------------------------------------------------------------------

def visits(times, gap=VISIT_MS):
    """Close times (ms, in order) as visits ``[(first, last)]``."""
    out = []
    for t in times:
        if out and t - out[-1][1] < gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [tuple(v) for v in out]


def match(enter, made):
    """The entrance visits that were misses.  Each made visit answers one entrance visit: one it came just before
    (the ball came back out), else the first one after it."""
    free = list(made)
    missed = []
    for first, last in enter:
        back = next((m for m in free if m[0] <= first <= m[1] + BACK_WITHIN_MS), None)
        hit = back or next((m for m in free if first <= m[0] <= last + MADE_WITHIN_MS), None)
        if hit is None:
            missed.append((first, last))
        else:
            free.remove(hit)
    return missed


def closes(session, lo, hi):
    """``{(node, bit): [ms, ...]}``: the playfield switches closing between *lo* and *hi*."""
    swmap = FR.switch_ids(session)
    out = collections.defaultdict(list)
    for e in session.events:
        if e.kind != FR.SWITCH or not FIRST_BOARD <= e.node < FR.SPI_NODE or not lo <= e.ms <= hi:
            continue
        m = swmap.get((e.node, e.id))
        if FR.switch_closed(e.a, m[1]) if m else e.a == 0:
            out[(e.node, e.id)].append(e.ms)
    for times in out.values():
        times.sort()
    return out


def _spans(session):
    """The session's games ``[{'lo', 'hi', 'finished', 'unix', 'balls': [[player, ms]], 'scores', 'players'}]``."""
    last = max((e.ms for e in session.events), default=0)
    out, cur, scores, ball_from = [], None, {}, 0
    named = None                                          # the game a name belongs to: initials come after its end
    for e in session.events:
        if e.kind == FR.SCORE:
            scores[e.node] = e.a | e.b << 32
        if e.kind != FR.MARK:
            continue
        if e.node == FR.MARK_GAME_START:
            if cur is not None:
                cur["hi"] = e.ms                          # a new game over the old one: that one never ended
            cur = {"lo": e.ms, "hi": last, "finished": False, "balls": [], "players": 1,
                   "who": {}, "turns": [], "up": 0, "modes": [], "type": "",
                   "unix": e.a if e.a > 1000000000 else session.start + e.ms // 1000}
            scores = cur["scores"] = {}
            ball_from = e.ms
            named = cur
            out.append(cur)
        elif e.node == FR.MARK_PLAYER:
            if named is not None and 1 <= e.id <= 4 and e.a <= FR.PLAYER_NAME and e.text:
                named["who"].setdefault(str(e.id), ["", "", ""])[e.a] = e.text
        elif e.node == FR.MARK_MODE_RESULT:               # PAD-2718: a mode the game's end stopped says so after it
            if named is not None and e.text:
                named["modes"].append([*FR.mode_result(e), e.text])
        elif e.node == FR.MARK_GAME_TYPE:
            if named is not None:
                named["type"] = e.text
        elif cur is None:
            continue
        elif e.node == FR.MARK_BALL_START:
            ball_from = e.ms
        elif e.node == FR.MARK_PLAYER_UP:
            cur["up"] = e.id
        elif e.node == FR.MARK_BALL_END:
            cur["balls"].append([e.a, max(0, e.ms - ball_from)])
            cur["turns"].append((e.ms, e.a))
            ball_from = e.ms
        elif e.node == FR.MARK_GAME_OVER:
            cur["hi"], cur["finished"] = e.ms, True
            cur = None
    for g in out:
        n = max([p for p, _ in g["balls"] if 1 <= p <= 4] + [int(p) for p in g["who"]] + [p for p, v in g["scores"].items() if v and 1 <= p <= 4],
                default=1)
        g["players"], g["scores"] = n, [g["scores"].get(p, 0) for p in range(1, n + 1)]
    return out


def _key(k):
    return "%d/%d" % k


def count_game(session, span, shots, names):
    """One game's numbers, as the cache keeps them.  *shots*: :func:`shot_map` of *names*."""
    at = closes(session, span["lo"], span["hi"])
    seen = {k: visits(t) for k, t in at.items() if not names or is_ball(k[0], names.get(k, "?"))}
    made, by = {}, {}
    ends = span["turns"]

    def add(what, key, times, col):
        for ms in times:                                  # to the player whose ball it was
            p = next((p for end, p in ends if ms <= end), span["up"])
            by.setdefault(str(p), {"shots": {}, "hits": {}})[what].setdefault(key, [0, 0])[col] += 1
    for s in shots:
        hit, came = seen.get(s["made"], []), seen.get(s["enter"], [])
        if s["made"] and s["enter"]:
            miss = match(came, hit)
        else:
            hit, miss = hit or came, []
        if hit or miss:
            key = _key(s["made"] or s["enter"])
            made[key] = [len(hit), len(miss)]
            if span["players"] > 1:
                add("shots", key, [v[0] for v in hit], 0)
                add("shots", key, [v[0] for v in miss], 1)
    if span["players"] > 1:
        for k, v in seen.items():
            add("hits", _key(k), [x[0] for x in v], 0)
            add("hits", _key(k), at[k], 1)
    own = {k: span[k] for k in ("modes", "type") if span[k]}     # only a card made since PAD-2718 says them
    return {"who": span["who"], "by": by, **own,
            "start": span["unix"], "seconds": (span["hi"] - span["lo"]) // 1000, "finished": span["finished"],
            "players": span["players"], "scores": span["scores"], "balls": span["balls"], "shots": made,
            "hits": {_key(k): [len(v), len(at[k])] for k, v in sorted(seen.items())}}


# ---- a machine's games -------------------------------------------------------------------------------------------

def _names_id(names):
    return hashlib.sha1(repr(sorted(names.items())).encode("utf-8")).hexdigest()[:12]


def _head(path):
    """``(carries the file before on, its session's start)`` of a history file."""
    try:
        with open(path, "rb") as f:
            h = f.read(16)
    except OSError:
        return False, 0
    return (h[4] == FR.SESSION_CONT, int.from_bytes(h[12:16], "little")) if len(h) == 16 else (False, 0)


def _chains(where, local, cache):
    """The files grouped into recordings: a file that carries on goes with the ones before it.
    ``[[(name, size), ...]]``, oldest first."""
    heads = {f[0]: f for c in cache for f in c["files"]}
    out, start = [], None
    for name, size in sorted(local):
        was = heads.get(name)
        cont, began = (was[2], was[3]) if was and was[1] == size else _head(os.path.join(where, name))
        if cont and out and began == start:
            out[-1].append([name, size, cont, began])
        else:
            out.append([[name, size, cont, began]])
        start = began
    return out


#: the records the counting reads; the rest of a file (lamp frames, coils) is most of it
_READ = {FR.SESSION, FR.SESSION_CONT, FR.TEXT, FR.SWITCH, FR.MARK, FR.SCORE, FR.SWMAP}


#: Each record's kind, as 1 = read by the counting, 2 = a session's start, 3 = a frame's bytes, 0 = skipped.
_KIND = bytes(2 if k in (FR.SESSION, FR.SESSION_CONT) else 1 if k in _READ else 3 if k == FR.DATA else 0
              for k in range(256))
_RUNS = re.compile(rb"[\x01\x02]+")
_LAST = re.compile(rb"[^\x03]\x03*(?=\x02|\Z)")           # the last record with a time before each session's end


def _slim(blob):
    """*blob* without the records the counting does not read, which is most of the time a file takes.  The last
    record before a session's end stays whatever it is: it says how long a game that never ended went on."""
    kinds = bytearray(blob[4:len(blob) // 16 * 16:16].translate(_KIND))
    for m in list(_LAST.finditer(kinds)):
        if kinds[m.start()] == 0:
            kinds[m.start()] = 1
    return b"".join([blob[m.start() * 16:m.end() * 16] for m in _RUNS.finditer(kinds)])


def _count_chain(where, files, names_of):
    """One recording's cache entry; ``said`` = the switch names a recording brings itself, None when it has none to
    bring (Stern's: the title's names are the app's)."""
    out = {"files": files, "v": VERSION, "title": "", "names": "", "games": []}
    blobs = []
    for f in files:
        try:
            with open(os.path.join(where, f[0]), "rb") as fh:
                blobs.append(_slim(fh.read()))
        except OSError:
            continue
    try:
        sessions = FR.read_files(blobs)
        out["title"] = title = next((s.title for s in sessions if s.title), "")
        if any(TR.maker_of(s) for s in sessions):
            names = TR.playfield_names(next((n for n in map(TR.names_of, reversed(sessions)) if n), {}))
            nid, shots = _names_id(names), shot_map(names, own=True)
            out["said"] = names
        else:
            names, nid, shots = names_of(title)
        out["names"] = nid
        for s in sessions:
            out["games"] += [count_game(s, g, shots, names) for g in _spans(s)]
    except Exception as e:                                 # noqa: BLE001 - one bad file never stops the page
        out["error"] = str(e)
    return out


def _namer():
    """``title -> (switch names, their id, shots)``, each title worked out once."""
    @functools.lru_cache(maxsize=None)
    def names_of(title):
        names = switch_names(title) if title else {}
        return names, _names_id(names), shot_map(names)
    return names_of


def _fresh(c, files, names_of):
    """Whether the cache entry *c* still holds what counting *files* would give."""
    return bool(c) and c["files"] == files and c.get("v") == VERSION \
        and ("said" in c or c["names"] == names_of(c["title"])[1])


def _read_counts(path):
    """The counted recordings kept in *path*, each with the switch names it brought itself."""
    kept = MH._json(path)
    was = kept.get("recordings", [])
    own = {i: {tuple(int(x) for x in k.split("/")): v for k, v in names.items()}
           for i, names in (kept.get("own") or {}).items()}
    for c in was:
        if c.get("names") in own:
            c["said"] = own[c["names"]]
    return was


def _write_counts(path, recs):
    data = {"recordings": [{k: v for k, v in c.items() if k != "said"} for c in recs]}
    own = {c["names"]: {_key(k): v for k, v in c["said"].items()} for c in recs if "said" in c}
    if own:
        data["own"] = own
    write_text_atomic(path, json.dumps(data, separators=(",", ":")))


def keep_past(mid, going):
    """The history is full and the files *going* are about to be deleted: what their games add up to is kept, so a year
    doesn't lose its first months.  The caller holds the history's lock."""
    try:
        where, going = MH.folder(mid), set(going)
        names_of, was = _namer(), _read_counts(os.path.join(where, CACHE))
        old = {c["files"][0][0]: c for c in was if c.get("files")}
        past = _read_counts(os.path.join(where, MH.PAST))
        have = {(c["title"], g["start"]) for c in past for g in c["games"]}
        new = []
        for files in _chains(where, MH._local(mid).values(), was):
            if not going & {f[0] for f in files}:
                continue
            c = old.get(files[0][0])
            c = c if _fresh(c, files, names_of) else _count_chain(where, files, names_of)
            games = [g for g in c["games"] if (c["title"], g["start"]) not in have]
            if games:
                new.append(dict(c, games=games))
        if new:
            _write_counts(os.path.join(where, MH.PAST), past + new)
    except Exception:                                      # noqa: BLE001 - the size limit holds whatever happens
        log.warning("the counts of deleted recordings", exc_info=True)


def everything(mid, recs):
    """*recs* with the recordings that are deleted by now before them, whose games are marked ``gone``.  A game that is
    still in a file is only there once."""
    live = {(c["title"], g["start"]) for c in recs for g in c["games"]}
    out = []
    for c in _read_counts(os.path.join(MH.folder(mid), MH.PAST)):
        games = [dict(g, gone=True) for g in c["games"] if (c["title"], g["start"]) not in live]
        if games:
            out.append(dict(c, games=games))
    return out + list(recs)


def recordings(mid, within=None):
    """``(recordings, left)``: every recording this computer holds of machine *mid*, counted: the cache, brought up
    to date, the newest first.  With *within* seconds it stops there, and *left* says how many are still to count."""
    until = time.monotonic() + within if within else None
    where = MH.folder(mid)
    path = os.path.join(where, CACHE)
    names_of = _namer()
    was = _read_counts(path)
    old = {c["files"][0][0]: c for c in was if c.get("files")}
    out, new, left = [], False, 0
    for files in reversed(_chains(where, MH._local(mid).values(), was)):
        c = old.get(files[0][0])
        if not _fresh(c, files, names_of):
            if until and time.monotonic() > until:
                left += 1
                continue
            c, new = _count_chain(where, files, names_of), True
        out.append(c)
    out.reverse()
    if new or not left and len(out) != len(was):
        _keep(mid, path, out)
    return out, left


def _keep(mid, path, recs):
    """Write the cache, unless the history is being collected or was wiped meanwhile: it is made again next time."""
    lock = MH._lock_of(mid)
    if not lock.acquire(timeout=0.2):
        return
    try:
        held = {n for n, _ in MH._local(mid).values()}
        recs = [c for c in recs if all(f[0] in held for f in c["files"])]
        if recs:
            _write_counts(path, recs)
        else:
            MH._remove(mid, CACHE)
    except OSError:
        pass
    finally:
        lock.release()


# ---- the playfield picture ---------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=4)
def _kept_picture(path, _when):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def picture(title):
    """*title*'s playfield with where its switches are (``machine_health.playfield``) or None: the copy this computer
    kept, else the emulator's, which it makes when it runs the title and which is kept from then on."""
    from . import game_timeline, machine_health
    path = game_timeline._names_file(title)[:-len(".json")] + ".playfield.json"
    try:
        return _kept_picture(path, os.path.getmtime(path))
    except (OSError, ValueError):
        pass
    pic = machine_health.playfield(game_timeline.tables_for(title))
    if pic:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_text_atomic(path, json.dumps(pic))
        except OSError:
            pass
    return pic


def offered(mfr):
    """Whether a maker's machines record their games, which is all the page needs."""
    key = getattr(mfr, "key", "")
    if key == "stern":          # parity: dispatch, Stern's own recorder is asked by era
        return mfr.current_era in ("spike2", "spike3")      # parity: PAD's modes on Spike 1 record no games
    # parity: PAD's modes on a Chicago Gaming or Pedretti machine record no games
    return trace_history.has(key)


# ---- who played --------------------------------------------------------------------------------------------------

def _book(mid):
    """``{'names': {person: name}, 'seats': {'<game's start>/<player>': name}}``: what the owner said."""
    b = MH._json(os.path.join(MH.folder(mid), MH.PLAYERS))
    return {k: dict(b.get(k) or {}) for k in ("names", "seats")}


def _keep_book(mid, book):
    where = MH.folder(mid)
    os.makedirs(where, exist_ok=True)
    write_text_atomic(os.path.join(where, MH.PLAYERS), json.dumps(book, indent=1, sort_keys=True))


def _seat_key(who, linked):
    login, initials = who[0], who[1].upper()
    login = login or linked.get(initials, "")
    return ("login:" + login if login else "initials:" + initials if initials else
            "name:" + who[2].casefold() if who[2] else "")


def _typed(games):
    """``{initials: name}`` for the initials that always came with one typed name, and that name with them.  A name left
    over from the last game's players goes with somebody else's initials too, and then neither says who the other is."""
    pairs, words = set(), {}
    for g in games:
        for _, initials, name in g["who"].values():
            if initials and name:
                pairs.add((initials.upper(), name.casefold()))
                words[name.casefold()] = name
    names, initials = collections.Counter(n for _, n in pairs), collections.Counter(i for i, _ in pairs)
    return {i: words[n] for i, n in pairs if names[n] == initials[i] == 1}


def _seats(mid, games):
    """Give every game its ``seats``: ``[(person, name)]`` by player, ``('', '')`` for one nobody named.  Two people of
    one name are one person: giving someone another's name joins them."""
    book = _book(mid)
    logins = collections.defaultdict(set)                 # initials -> the logins that entered them
    said = {}                                             # login -> its name or, failing that, its latest initials
    for g in games:
        for login, initials, name in g["who"].values():
            if login:
                logins[initials.upper()].add(login)
                if name or initials and not said.get(login, ("", 0))[1]:
                    said[login] = (name or initials.upper(), bool(name))
    linked = {i: next(iter(ls)) for i, ls in logins.items() if i and len(ls) == 1}
    typed, order = _typed(games), []
    for g in games:
        g["seats"], g["keys"] = [], []
        for p in range(1, g["players"] + 1):
            who = g["who"].get(str(p), ["", "", ""])
            key = _seat_key(who, linked)
            name = book["names"].get(key, "")
            hand = book["seats"].get("%d/%d" % (g["id"], p), "")
            if hand:
                key, name = "", hand
            elif key and not name:
                kind, what = key.split(":", 1)
                if kind == "login":
                    if what not in said and what not in order:
                        order.append(what)
                    what = said[what][0] if what in said else "Insider player %d" % (order.index(what) + 1)
                else:
                    what = who[2] or typed.get(what, what)
                name = what
            g["seats"].append((name.casefold(), name))
            g["keys"].append(key)


def _clean(name):
    return " ".join(str(name or "").split())[:24]


def _one_numbering(recs):
    """*recs* with every title's switches where its newest game has them: another version of a game may number them
    another way, and a switch is the same one by its name."""
    newest, out = {}, []
    for c in recs:
        if c.get("said"):
            newest[c["title"]] = c
    for c in recs:
        now = newest.get(c["title"])
        if now and c.get("said") and c["names"] != now["names"]:
            at = {v: _key(k) for k, v in now["said"].items()}
            to = {_key(k): at.get(v, "") for k, v in c["said"].items()}

            def moved(part):
                return dict(part, **{w: {to[k]: v for k, v in part[w].items() if to.get(k)} for w in ("shots", "hits")})
            c = dict(c, games=[dict(moved(g), by={p: moved(b) for p, b in g["by"].items()}) for g in c["games"]])
        out.append(c)
    return out


def _names_now(title, recs):
    """``(names, own)``: *title*'s switch names, and whether its games brought them."""
    own = [c["said"] for c in recs if c["title"] == title and "said" in c]
    if own:
        return next((n for n in reversed(own) if n), {}), True
    return (switch_names(title) if title else {}), False


def _games(mid, recs):
    """Every game of *recs*, and of the recordings that are deleted by now (``gone``), oldest first, with who played."""
    recs = everything(mid, recs)
    shift = MH._int(MH.state(mid).get("clock_shift") or 0) or 0
    games = [dict(g, id=g["start"], start=g["start"] + shift, title=c["title"], file=_file_of(c, g["start"]))
             for c in _one_numbering(recs) for g in c["games"]]
    games.sort(key=lambda g: g["start"])
    _seats(mid, games)
    return games


def best_scores(names):
    """``{game: score}``: the best finished game of the people called *names* (names or initials), by game, over every
    machine with games recorded on this computer (PAD-2552)."""
    mine, out = {n.casefold() for n in names}, {}
    try:
        mids = [m for m in os.listdir(MH.root()) if os.path.isdir(MH.folder(m))] if mine else []
    except OSError:
        return out
    for mid in mids:
        try:
            games = _games(mid, recordings(mid)[0])
        except Exception:                                   # noqa: BLE001 - one machine's bad file; the others count
            continue
        for g in games:
            if not g["finished"]:
                continue
            for p, score in enumerate(g["scores"], 1):
                _login, initials, name = g["who"].get(str(p), ["", "", ""])
                seat = g["seats"][p - 1][1] if p <= len(g["seats"]) else ""
                if score and {initials.casefold(), name.casefold(), seat.casefold()} & mine:
                    title = title_name(g["title"])
                    out[title] = max(out.get(title, 0), score)
    return out


def played(mid):
    """Every game of machine *mid* as ``(title, start, [(who, score or None, [a ball's ms, ...]), ...])``, by player:
    what core/players.py works a suggested handicap out of. A game cut short has no scores."""
    return [(g["title"], g["start"],
             [(name, g["scores"][p - 1] if g["finished"] and p <= len(g["scores"]) else None,
               [ms for q, ms in g["balls"] if q == p]) for p, (_who, name) in enumerate(g["seats"], 1)])
            for g in _games(mid, recordings(mid)[0])]


def finished(mid, since=0):
    """Machine *mid*'s games from unix time *since* on that were played to their end, for core/trophies.py: ``[{'title',
    'start', 'end', 'names', 'scores', 'type', 'modes': [[player, won, points, mode]]}]``, oldest first.  A name is what
    the machine or the owner said ('' for a player nobody named); an Insider login without a name is nobody's."""
    out = []
    for g in _games(mid, recordings(mid)[0]):
        if not g["finished"] or g["start"] < since:
            continue
        names = ["" if name.startswith("Insider player ") and key.startswith("login:") else name
                 for (_who, name), key in zip(g["seats"], g["keys"])]
        out.append({"title": title_name(g["title"]), "start": g["start"], "end": g["start"] + g["seconds"], "names": names,
                    "scores": list(g["scores"]), "type": g.get("type", ""), "modes": g.get("modes", [])})
    return out


def rename(mid, person, name):
    """Call *person* (a page's ``people`` id) *name* from now on, in every game.  Returns their new id."""
    name, book = _clean(name), _book(mid)
    if not name or not person:
        return person
    for g in _games(mid, recordings(mid, 0)[0]):
        for key, (who, _) in zip(g["keys"], g["seats"]):
            if who == person and key:
                book["names"][key] = name
    for seat, was in book["seats"].items():
        if was.casefold() == person:
            book["seats"][seat] = name
    _keep_book(mid, book)
    return name.casefold()


def seat(mid, game, player, name):
    """Say who *player* of the game with the id *game* was; '' goes back to what the machine knows."""
    book, at = _book(mid), "%d/%d" % (int(game), int(player))
    if _clean(name):
        book["seats"][at] = _clean(name)
    else:
        book["seats"].pop(at, None)
    _keep_book(mid, book)


def _people(rows, two):
    """A line for each person in *rows*, the one with the most games first.  *two*: the shots that can be missed."""
    out = {}
    for g in rows:
        for p, (who, name) in enumerate(g["seats"], 1):
            if not who:
                continue
            r = out.setdefault(who, {"id": who, "name": name, "games": 0, "scores": [], "balls": [], "made": 0,
                                     "missed": 0, "won": 0, "against": 0})
            r["games"] += 1
            r["balls"] += [ms for q, ms in g["balls"] if q == p]
            for k, (a, b) in _part(g, p)["shots"].items():
                if k in two:
                    r["made"] += a
                    r["missed"] += b
            if g["finished"]:
                r["scores"].append(g["scores"][p - 1])
                if g["players"] > 1:
                    r["against"] += 1
                    r["won"] += g["scores"][p - 1] == max(g["scores"]) and g["scores"][p - 1] > 0
    for r in out.values():
        scores, balls, tries = r.pop("scores"), r.pop("balls"), r["made"] + r["missed"]
        r.update(best=max(scores, default=None), score=_mean(scores), ball_s=_mean(ms / 1000 for ms in balls),
                 rate=round(100 * r["made"] / tries) if tries else None)
    return sorted(out.values(), key=lambda r: (-r["games"], r["id"]))


def _part(g, p):
    """Player *p*'s part of game *g*'s shots and hits."""
    return g if g["players"] == 1 else g["by"].get(str(p)) or {"shots": {}, "hits": {}}


# ---- the page ----------------------------------------------------------------------------------------------------

def _file_of(chain, start):
    """The history file a game that started at *start* (the machine's clock) is in: files are named by it."""
    names = [f[0] for f in chain["files"]]
    return next((n for n in reversed(names) if int(n.split("-")[0]) <= start + 1), names[0])


def _pick(games, span, now):
    if span == "month":
        return [g for g in games if g["start"] >= now - 30 * 86400]
    return games[-10:] if span == "ten" else games


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def page_state(mid, title="", span="all", now=None, within=None, player=""):
    """What the Play statistics page shows of machine *mid*: its *title* (the one played last when it is '' or not
    there), over *span* (:data:`SPANS`), for everyone or for one *player* (a ``people`` id).  *within*: as :func:`recordings`; ``left`` = recordings still to count."""
    now = time.time() if now is None else now
    recs, left = recordings(mid, within)
    games = [g for g in _games(mid, recs) if not g.get("gone")]       # each of its games can be opened
    titles = sorted({g["title"] for g in games})
    if title not in titles:
        title = games[-1]["title"] if games else ""
    span = span if span in dict(SPANS) else "all"
    names, own = _names_now(title, recs)

    def bare(k):                                           # a switch nobody named
        node, bit = (int(x) for x in k.split("/"))
        return TR.label_of(node, bit) if own else "%s bit %d" % (FR.board(node), bit)
    smap = shot_map(names, own)
    of_title = [g for g in games if g["title"] == title]
    known = {who: name for g in of_title for who, name in g["seats"] if who}
    player = player if player in known else ""
    played = collections.Counter(who for g in of_title for who, _ in g["seats"] if who)
    # the last ten games of a player are the last ten they played
    rows = _pick([g for g in of_title if not player or player in (w for w, _ in g["seats"])], span, now)
    done = [g for g in rows if g["finished"]]
    people = _people(rows, {_key(s["made"]) for s in smap if s["made"] and s["enter"]})

    def mine(g):
        return [p for p, (who, _) in enumerate(g["seats"], 1) if not player or who == player]
    total, hits = collections.defaultdict(lambda: [0, 0]), collections.defaultdict(lambda: [0, 0])
    for g in rows:
        for part in ([_part(g, p) for p in mine(g)] if player else [g]):
            for into, what in ((total, "shots"), (hits, "hits")):
                for k, (a, b) in part[what].items():
                    into[k][0] += a
                    into[k][1] += b
    shots = []
    for s in smap:
        k = _key(s["made"] or s["enter"])
        made, missed = total.get(k, (0, 0))
        both = bool(s["made"] and s["enter"])
        shots.append({"name": s["name"], "made": made, "missed": missed if both else None,
                      "rate": round(100 * made / (made + missed)) if both and made + missed else None,
                      "reached": not s["made"], "dead": both and not made and missed >= DEAD_TRIES,
                      "spins": hits[k][1] if s["spinner"] and k in hits else None})
    if not names:                                          # no names: every switch, by its board
        for k, (n, _) in hits.items():
            shots.append({"name": bare(k), "made": n, "missed": None, "rate": None,
                          "reached": False, "dead": False, "spins": None})
    shots.sort(key=lambda s: (-s["made"] - (s["missed"] or 0), s["name"].lower()))

    def balls_of(g):
        return [ms for p, ms in g["balls"] if not player or p in mine(g)]

    def scores_of(g):
        return [max(g["scores"][p - 1] for p in mine(g))] if player else g["scores"]
    balls = [ms for g in rows for ms in balls_of(g)]
    return {
        "player": player, "player_name": known.get(player, ""), "people": people,
        "players": [[w, known[w]] for w, _ in played.most_common()],
        "mid": mid, "title": title, "span": span, "titles": titles,
        "title_names": {t: title_name(t) for t in titles}, "left": left, "named": bool(names),
        "own": bool(own),
        "games": len(rows), "unfinished": len(rows) - len(done), "balls": len(balls),
        "game_s": _mean(g["seconds"] for g in done), "longest_s": max((g["seconds"] for g in done), default=None),
        "ball_s": _mean(ms / 1000 for ms in balls), "best": max((v for g in done for v in scores_of(g)), default=None),
        "shots": shots,
        "trend": [{"start": g["start"], "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(g["start"])),
                   "seconds": g["seconds"], "ball_s": _mean(ms / 1000 for ms in balls_of(g)),
                   "scores": scores_of(g), "id": g["id"], "all": g["scores"], "who": g["seats"],
                   "finished": g["finished"], "file": g["file"]} for g in rows],
        "hits": [{"at": k, "name": _said(names.get(tuple(int(x) for x in k.split("/")), "")) or
                  bare(k), "n": n}
                 for k, (n, _) in sorted(hits.items(), key=lambda r: -r[1][0])],
    }
