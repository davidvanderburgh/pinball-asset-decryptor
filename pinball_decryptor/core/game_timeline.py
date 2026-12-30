"""One recorded machine game as a timeline (PAD-1792).

David (2026-12-01, the machine troubleshooting set): "more ways for mode makers to troubleshoot issues on their
machines". PAD-1785 was found by reading mode.log out of a logs zip by hand; a mode maker whose tester says "the
ball drained when the video started" should open the tester's zip and see it.

A game comes from one of two places:

- the machine's game history on this computer (core/machine_history.py collects it): the flight record only;
- a logs zip (Grab logs on the Network tab makes one, on any computer): the flight record, plus the mode log, the
  health samples and the crash records, which the timeline puts on the same clock.

Everything is put on one clock, the recorder's, in milliseconds from the game's start (0). The mode log's own clock
is joined by the marks the runtime stamps with it (flight_record.clock_shift); the health samples and the crash
records carry the machine's unix time, joined by the game's start mark (its ``a`` is the unix time the game started).
A game the flight recorder did not record (an older card, a Jersey Jack machine) is read from the input trace, which
is on the mode log's clock already.

:func:`from_zip` / :func:`from_history` read a source, :func:`games` lists its games, :func:`build` makes one game's
timeline (a dict the Network tab's Game timeline page draws), :func:`export_text` writes a span of it as text.
"""
from __future__ import annotations

import bisect
import collections
import io
import os
import re
import tempfile
import time
import zipfile
from dataclasses import dataclass, field

from . import flight_record as FR
from . import trace_record

#: the lanes, top to bottom: (id, label, what it holds)
LANES = (
    ("mark", "Game", "The game starting and ending, each ball and tilts."),
    ("mode", "Our modes", "PAD's modes starting and stopping, starts refused, and every line they logged."),
    ("score", "Scores", "Each player's score, every time it changed."),
    ("switch", "Switches", "Each switch closing and opening."),
    ("coil", "Coils", "Each coil firing or switching off."),
    ("lamp", "Lights and motors", "What the game sent the node boards for lights, flashers and motors."),
    ("health", "Health", "The machine's processor, memory, heat and the game's pace, sampled every 10 seconds."),
    ("board", "Board faults", "A node board that did not answer or reported a fault."),
    ("crash", "Crash", "The game crashing or hanging, with what the crash record says."),
)
LANE_NAMES = {k: label for k, label, _ in LANES}
#: before a game's start and after its end, so the Start press and what came straight after are in
LEAD_MS, TAIL_MS = 5000, 5000
#: lamp frames to one board closer together than this are one event ("12 frames")
LAMP_MERGE_MS = 250
#: health samples and crash records this far outside the game still count as its own
HEALTH_SLACK_S, CRASH_SLACK_S = 15, 60
CRASH_LINES = 60
#: the emulator's recorded games: what the page says they are from, and the most it lists
RIG_ORIGIN, MAX_LISTED = "the emulator on this computer", 60
#: a score this close to a ball ending (or starting) was written because of it; any other was written as it changed
SCORE_MARK_MS = 60

HISTORY_PREFIX = "dump/pad_history/"
FLIGHT_NAMES = ("dump/pad_flight.1", "dump/pad_flight")
MODE_LOGS = ("dump/mode.log.3", "dump/mode.log.2", "dump/mode.log.1", "dump/mode.log")
HEALTH_NAMES = ("dump/pad_health.1", "dump/pad_health")
CRASH_FILE = re.compile(r"^dump/pad_crashes/crash-\d+\.txt$")
TRACE_NAMES = ("dump/pad_input_trace.1", "dump/pad_input_trace")
JJP_TRACE_NAMES = ("jjpe/temp/pad_input_trace.log.1", "jjpe/temp/pad_input_trace.log")
JJP_MODE_LOG = "jjpe/temp/jjpmodes.log"
LOGLINE = re.compile(r"^\s*(\d+) \[([^\]]*)\] (.*)$")
SW_LINE = re.compile(r"^\[sw\] (\d+) ms ([+-])(\d+)")
BALL_LINE = re.compile(r"^\[trace\] (\d+) ms ball_end (\d+) player (-?\d+) scores ([\d ]+)")
OVER_LINE = re.compile(r"^\[trace\] (\d+) ms game (\d+) over")


class TimelineError(Exception):
    """Said to the user as it is."""


@dataclass
class Bundle:
    """What one source holds. *history*: ``{file name: bytes}`` of the game history (oldest first)."""
    origin: str                                   # said on the page: "this computer's copy", "logs.zip"
    path: str = ""                                # the zip, when it is one
    history: dict = field(default_factory=dict)
    flight: list = field(default_factory=list)    # PAD-1787's first recorder's two files, oldest first
    mode_log: str = ""
    health: str = ""
    crashes: dict = field(default_factory=dict)   # {name: text}
    trace: str = ""
    jjp: bool = False
    mid: str = ""                                 # the machine's folder, for a game from this computer's copy
    tables: dict = field(default_factory=dict)    # an emulator rig's name tables: {title: {file name: bytes}}
    parts: list = field(default_factory=list)     # PAD-2353: the rigs, each a Bundle, when it holds several
    _sessions: list = None

    def sessions(self):
        """Every flight record session the bundle holds, a continued one joined to the one it carries on."""
        if self._sessions is None:
            blobs = list(self.flight) + [self.history[n] for n in sorted(self.history)]
            out = []
            for blob in blobs:
                try:
                    out += FR.read_files([blob])
                except (FR.FormatError, Exception):     # noqa: BLE001 - one file that does not read never stops the rest
                    continue
            joined = []
            for s in out:
                if s.continued and joined and joined[-1].start == s.start:
                    joined[-1].events.extend(s.events)
                    joined[-1].stats.update(s.stats)
                    for k, v in s.texts.items():
                        joined[-1].texts.setdefault(k, v)
                else:
                    joined.append(s)
            self._sessions = joined
        return self._sessions


# ---- reading a source -------------------------------------------------------------------------------------------

def from_zip(path):
    """A logs zip, as Grab logs makes it on any computer."""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            have = set(names)

            def text(name):
                return z.read(name).decode("utf-8", "replace") if name in have else ""
            jjp = any(n.startswith("jjpe/") for n in names)
            b = Bundle(origin=os.path.basename(path), path=path, jjp=jjp)
            for n in sorted(names):
                base = n[len(HISTORY_PREFIX):] if n.startswith(HISTORY_PREFIX) else ""
                if base and FR.HISTORY_NAME.match(base):
                    b.history[base] = z.read(n)
                elif CRASH_FILE.match(n):
                    b.crashes[n.rsplit("/", 1)[1]] = text(n)
            b.flight = [z.read(n) for n in FLIGHT_NAMES if n in have]
            if jjp:
                from .machine_replay import jjp_mode_log
                b.mode_log = jjp_mode_log(text(JJP_MODE_LOG))
                b.trace = "".join(text(n) for n in JJP_TRACE_NAMES)
            else:
                b.mode_log = "".join(text(n) for n in MODE_LOGS)
                b.trace = "".join(text(n) for n in TRACE_NAMES)
            b.health = "".join(text(n) for n in HEALTH_NAMES)
    except (OSError, zipfile.BadZipFile, KeyError):
        raise TimelineError("That is not a logs zip. Grab logs, on the Network tab's Machine care, makes one.") from None
    if not (b.history or b.flight or b.trace):
        raise TimelineError("This zip holds no recorded game: it has no game history and no input trace. Save the "
                            "logs again with the game history in it.")
    return b


def from_history(mid, name, folder):
    """The game in history file *name* of this computer's copy of machine *mid* (its *folder*), with the files after
    it that carry the same game on."""
    try:
        files = sorted(n for n in os.listdir(folder) if FR.HISTORY_NAME.match(n))
    except OSError:
        files = []
    if name not in files:
        raise TimelineError("This computer no longer holds that game.")
    b = Bundle(origin="this computer's copy of the machine's history", mid=mid)
    i = files.index(name)
    while i > 0:                    # a file that carries a session on: from the file the session began in (switch map)
        with open(os.path.join(folder, files[i]), "rb") as f:
            head = f.read(16)
        if len(head) < 16 or head[4] != FR.SESSION_CONT:
            break
        i -= 1
    for n in files[i:files.index(name) + 1]:
        with open(os.path.join(folder, n), "rb") as f:
            b.history[n] = f.read()
    for n in files[files.index(name) + 1:]:
        with open(os.path.join(folder, n), "rb") as f:
            blob = f.read()
        if len(blob) < 16 or blob[4] != FR.SESSION_CONT:
            break
        b.history[n] = blob
    return b


def from_rigs(blob):
    """The games the emulator recorded, from the zip tools/spike2_emu/rec_games.sh makes: a :class:`Bundle` with
    one part per rig (Spike 2's and Spike 3's)."""
    rigs = {}
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for n in z.namelist():
                rig, _, rest = n.partition("/")
                rigs.setdefault(rig, {})[rest] = z.read(n)
    except zipfile.BadZipFile:
        raise TimelineError("The emulator's recorded games could not be read. Is the emulator set up on this "
                            "computer?") from None
    out = Bundle(origin=RIG_ORIGIN)
    for rig in sorted(rigs):
        files = rigs[rig]

        def text(name):
            return files.get(name, b"").decode("utf-8", "replace")
        b = Bundle(origin=RIG_ORIGIN, mode_log="".join(text(n) for n in MODE_LOGS),
                   health="".join(text(n) for n in HEALTH_NAMES))
        for n in sorted(files):
            if n.startswith(HISTORY_PREFIX) and FR.HISTORY_NAME.match(n[len(HISTORY_PREFIX):]):
                b.history[n[len(HISTORY_PREFIX):]] = files[n]
            elif CRASH_FILE.match(n):
                b.crashes[n.rsplit("/", 1)[1]] = text(n)
            elif n.startswith("tables/") and n.count("/") == 2:
                _t, title, name = n.split("/")
                b.tables.setdefault(title, {})[name] = files[n]
        out.parts.append(b)
    if not games(out):
        raise TimelineError("The emulator hasn't recorded a game on this computer yet. Play one with one of your "
                            "modes on, or with Watch the health on, and it is listed here.")
    return out


def part_of(bundle, key):
    """``(bundle, key)`` of the one source that holds game *key*: the rig's, when *bundle* holds several."""
    if not bundle.parts:
        return bundle, key
    n, _, rest = key.partition(":")
    try:
        return bundle.parts[int(n)], rest
    except (ValueError, IndexError):
        raise TimelineError("That game is not in these logs.") from None


# ---- the games in a source --------------------------------------------------------------------------------------

def _flight_games(session):
    """``[(start mark, end ms or None, unix start)]`` of a session's games."""
    out, cur = [], None
    for e in session.events:
        if e.kind != FR.MARK:
            continue
        if e.node == FR.MARK_GAME_START:
            if cur is not None:
                out.append(cur)
            unix = e.a if e.a > 1000000000 else session.start + e.ms // 1000
            cur = [e, None, unix]
        elif e.node == FR.MARK_GAME_OVER and cur is not None:
            cur[1] = e.ms
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def games(bundle):
    """Every game the source holds, oldest first: ``[{'key', 'started', 'seconds', 'title', 'label', 'crash',
    'source'}]``. A session with a crash and no game is listed too: the crash is what is asked about."""
    if bundle.parts:
        out = [dict(g, key="%d:%s" % (i, g["key"])) for i, b in enumerate(bundle.parts) for g in games(b)]
        return sorted(out, key=lambda g: g["started"])[-MAX_LISTED:]
    out = []
    starts = []
    for si, s in enumerate(bundle.sessions()):
        last = max((e.ms for e in s.events), default=0)
        crashed = any(e.kind == FR.MARK and e.node == 12 for e in s.events)
        found = _flight_games(s)
        for gi, (mark, end, unix) in enumerate(found):
            stop = end if end is not None else last
            out.append(dict(key="f%d.%d" % (si, gi), started=unix, seconds=max(0, (stop - mark.ms) // 1000),
                            title=_title(s), finished=end is not None,
                            crash=crashed and (end is None or gi == len(found) - 1), source="flight"))
            starts.append(unix)
        if not found and crashed:
            out.append(dict(key="f%d.s" % si, started=s.start, seconds=last // 1000, title=_title(s),
                            finished=False, crash=True, source="flight"))
    from . import machine_replay as MRP
    for g in MRP.games_in(bundle.trace):
        if any(abs(g.started - u) <= 2 for u in starts):
            continue                                 # the flight record has it, with every switch and coil
        out.append(dict(key="t%d" % g.index, started=g.started, seconds=g.seconds, title=g.title,
                        finished=g.complete, crash=False, source="trace"))
    out.sort(key=lambda g: g["started"])
    for g in out:
        g["label"] = _label(g)
    return out


def key_of_file(found, name):
    """The key, among *found* (:func:`games`), of the game history file *name* holds: one run of the machine can
    hold many games, each in its own file, named by the second the file was begun."""
    m = FR.HISTORY_NAME.match(name or "")
    timed = [g for g in found if g["source"] == "flight" and g["started"] > 1000000000]
    if not m or not timed:
        return ""
    unix = int(name.split("-")[0])
    return min(timed, key=lambda g: abs(g["started"] - unix))["key"]


def _title(session):
    t, v = FR.game_name(session)
    return ("%s %s" % (t, v if v != "?" else "")).strip() if t else session.title


def _label(g):
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(g["started"])) if g["started"] > 1000000000 else "time not known"
    m, s = divmod(g["seconds"], 60)
    bits = [when, "%d min %02d s" % (m, s) if m else "%d s" % s]
    if g.get("title"):
        bits.append(g["title"])
    if g["crash"]:
        bits.append("crashed")
    elif not g["finished"]:
        bits.append("no game over")
    if g["source"] == "trace":
        bits.append("switches only")
    return ", ".join(bits)


# ---- one game's timeline ----------------------------------------------------------------------------------------

def build(bundle, key, names=None):
    """The timeline of game *key* (:func:`games`). *names*: flight_record.names() of the game's title, or None.
    ``{'title', 'started', 'end_ms', 'lo', 'hi', 'events': [[t ms, lane, name, what]], 'details': {index: text},
    'summary', 'notes', 'origin', 'key'}``. Events are in time order; *t* is ms from the game's start."""
    names = names or {"switch": {}, "coil": {}}
    if bundle.parts:
        part, inner = part_of(bundle, key)
        return dict(build(part, inner, names), key=key)
    if key.startswith("f"):
        si, gi = key[1:].split(".")
        try:
            s = bundle.sessions()[int(si)]
        except (IndexError, ValueError):
            raise TimelineError("That game is not in these logs.") from None
        found = _flight_games(s)
        if gi == "s":
            return _from_session(bundle, s, None, names, key)
        try:
            return _from_session(bundle, s, found[int(gi)], names, key)
        except (IndexError, ValueError):
            raise TimelineError("That game is not in these logs.") from None
    from . import machine_replay as MRP
    for g in MRP.games_in(bundle.trace):
        if "t%d" % g.index == key:
            return _from_trace(bundle, g, names, key)
    raise TimelineError("That game is not in these logs.")


class _Events:
    def __init__(self):
        self.rows = []
        self.details = {}

    def add(self, t, lane, name, what, detail=""):
        if detail:
            self.details[len(self.rows)] = detail
        self.rows.append([int(t), lane, name or "", what])


def _sw_name(names, swmap, node, bit):
    n = FR._switch_name(names, node, bit)
    m = swmap.get((node, bit))
    if n:
        return n
    if m and names.get("own"):
        return "Switch %d" % m[0]
    if m:
        return "switch %d (%s bit %d)" % (m[0], FR.board(node), bit)
    return "%s bit %d" % (FR.board(node), bit)


def _coil_name(names, node, idx):
    return names.get("coil", {}).get((node, idx)) or "%s coil %d" % (FR.board(node), idx)


def _from_session(bundle, s, game, names, key):
    swmap = FR.switch_ids(s)
    last = max((e.ms for e in s.events), default=0)
    if game is not None:
        mark, end, unix = game
        t0 = mark.ms
        hi_ms = (end if end is not None else last) + TAIL_MS
        lo_ms = t0 - LEAD_MS
    else:
        mark, end, unix = None, None, s.start
        t0, lo_ms, hi_ms = 0, 0, last + TAIL_MS
    ev = _Events()
    sw_edges = collections.Counter()
    modes = collections.OrderedDict()
    refused = []
    crashes = []
    faults = 0
    scores = {}
    changes = []                                      # [t, player, score]: each score as it became
    balls = []
    players = set()
    lamp_open = {}                                    # board -> the row of its frames being merged
    for e in sorted(s.events, key=lambda e: e.ms):
        if not lo_ms <= e.ms <= hi_ms:
            continue
        t = e.ms - t0
        k = e.kind
        if k == FR.SWITCH:
            m = swmap.get((e.node, e.id))
            closed = FR.switch_closed(e.a, m[1]) if m else e.a == 0
            name = _sw_name(names, swmap, e.node, e.id)
            if 0 <= t and (end is None or e.ms <= end):
                sw_edges[(e.node, e.id)] += 1
            ev.add(t, "switch", name, "closed" if closed else "opened")
        elif k == FR.COIL:
            what = e.a & 0xff
            if what == 1:
                said = "fired (power %d/%d)" % (e.a >> 8 & 0xff, e.a >> 16 & 0xff)
            else:
                said = {2: "fired by a rule", 3: "off"}.get(what, "command %d" % what)
            ev.add(t, "coil", _coil_name(names, e.node, e.id), said)
        elif k == FR.OUT:
            row = lamp_open.get(e.node)
            if row is not None and e.ms - row[0] <= LAMP_MERGE_MS:
                row[0], row[1] = e.ms, row[1] + 1
                ev.rows[row[2]][3] = "%d frames sent" % row[1]
            else:
                lamp_open[e.node] = [e.ms, 1, len(ev.rows)]
                ev.add(t, "lamp", FR.board(e.node), "frame sent (command %#04x)" % (e.id & 0xff))
        elif k in (FR.FAULT, FR.FAULTS):
            faults += 1 if k == FR.FAULT else e.a
            ev.add(t, "board", FR.board(e.node), FR.describe(e).split(": ", 1)[-1] if k == FR.FAULT
                   else '%d more "%s" in the minute before' % (e.a, FR.FAULT_WHAT.get(e.id, e.id)))
        elif k == FR.SCORE:
            was = scores.get(e.node, 0)
            scores[e.node] = e.a | e.b << 32
            if scores[e.node] != was:                  # the runtime says every player's at each ball's end too
                ev.add(t, "score", "Player %d" % e.node, "{:,}".format(scores[e.node]))
                changes.append([t, e.node, scores[e.node]])
        elif k == FR.MARK:
            _mark(ev, e, t, modes, refused, crashes, balls, players, scores)
    notes = []
    if changes and not _scores_live(changes, [r for r in ev.rows if r[1] == "mark"]):
        notes.append("This game's scores were recorded at the end of each ball only.")
    # the mode log, on the recorder's clock
    shift = FR.clock_shift(s)
    if bundle.mode_log and game is not None:
        if shift is None:
            notes.append("The mode log is not shown: this card's runtime does not stamp its clock on the record.")
        else:
            lines = _log_part(bundle.mode_log, lo_ms + shift, hi_ms + shift, set(n.lower() for n in modes))
            for ms, tag, text in lines:
                ev.add(ms - shift - t0, "mode", "PAD" if tag == "pad" else tag, text)
            if not lines:
                notes.append("The mode log in these logs has no lines from this game: it has rotated out.")
    elif not bundle.mode_log and bundle.mid:
        notes.append("Only the machine's own record is on this computer. A logs zip also has the mode log, the "
                     "health numbers and any crash record.")
    _health(ev, bundle.health, unix, (hi_ms - t0) / 1000.0)
    _crash_records(ev, bundle.crashes, unix, (hi_ms - t0) / 1000.0, crashes)
    order = sorted(range(len(ev.rows)), key=lambda i: ev.rows[i][0])
    rows = [ev.rows[i] for i in order]
    where = {old: new for new, old in enumerate(order)}
    details = {where[i]: d for i, d in ev.details.items()}
    never, hit, there = [], set(sw_edges), list(swmap)
    if names.get("own"):        # another maker's record lists every number the game could use: count the named switches
        there = [at for at in swmap if at in hit or FR._switch_name(names, *at)]
    if there and game is not None:
        never = sorted({_sw_name(names, swmap, node, bit) for (node, bit) in there if (node, bit) not in hit})
    final = [scores.get(p, 0) for p in range(1, 5)]
    n_players = max([p for p in players if 1 <= p <= 4] + [i + 1 for i, v in enumerate(final) if v] + [1])
    summary = dict(
        seconds=max(0, ((end if end is not None else last) - t0) // 1000),
        finished=end is not None, players=n_players if game is not None else 0,
        scores=final[:n_players] if game is not None else [], balls=len(balls),
        modes=[dict(name=n, starts=v["starts"], layer=v["layer"]) for n, v in modes.items()],
        refused=sorted(set(refused)), never_hit=never, switches=len(there), crashes=crashes, faults=faults)
    return dict(key=key, origin=bundle.origin, title=_title(s), started=unix, lo=lo_ms - t0, hi=hi_ms - t0,
                end_ms=(end - t0) if end is not None else None, events=rows, details=details, summary=summary,
                scores=changes, notes=notes, source="flight")


def _scores_live(changes, marks):
    """Whether the record says the scores as they changed (PAD-2353's runtime), not only as each ball ended."""
    at = sorted(r[0] for r in marks)
    for t, _p, _v in changes:
        i = bisect.bisect_left(at, t - SCORE_MARK_MS)
        if i == len(at) or at[i] > t + SCORE_MARK_MS:
            return True
    return False


def _mark(ev, e, t, modes, refused, crashes, balls, players, scores):
    n = e.node
    if n in (8, 9, 10):
        name = e.text or "a mode"
        if n == 8:
            v = modes.setdefault(name, {"starts": 0, "layer": False})
            v["starts"] += 1
            v["layer"] = v["layer"] or e.id == 1
            ev.add(t, "mode", name, "started as a layer (priority %d)" % e.a if e.id == 1 else "started")
        elif n == 9:
            ev.add(t, "mode", name, "stopped")
        else:
            refused.append(name)
            ev.add(t, "mode", name, "start refused: another mode was running")
        return
    if n in (12, 13, 14):
        what = {12: "the game crashed", 13: "the game hung", 14: "the game went on after hanging"}[n]
        if n == 12:
            crashes.append("The game crashed %s into the game." % _clock(t))
        ev.add(t, "crash", "Game", what)
        return
    if n == FR.MARK_BALL_START:
        ev.add(t, "mark", "Ball %d" % e.id if e.id else "Ball", "ball %d started" % e.id if e.id else "ball started")
    elif n == FR.MARK_BALL_END:
        p = e.a - (1 << 32) if e.a >= 1 << 31 else e.a
        players.add(p)
        balls.append(t)
        ev.add(t, "mark", "Ball %d" % e.id, "ball %d ended (player %d), scores %s" % (
            e.id, p, "  ".join("{:,}".format(scores.get(q, 0)) for q in range(1, 5) if scores.get(q))))
    elif n == 11:
        players.add(e.id)
        ev.add(t, "mark", "Player %d" % e.id if e.id else "Player", "player %d up" % e.id if e.id else "player up")
    elif n == FR.MARK_PLAYER:
        ev.add(t, "mark", "Player %d" % e.id, FR.player_said(e))
    elif n == FR.MARK_MODE_RESULT:
        ev.add(t, "mark", "Player %d" % FR.mode_result(e)[0], FR.result_said(e))
    else:
        what = FR.MARKS.get(n, "mark %d" % n)
        ev.add(t, "mark", "Game", what + (" " + e.text if e.text else ""))


def _log_part(mode_log, lo, hi, mode_names):
    """``[(ms, tag, text)]`` of the mode log between *lo* and *hi* on its own clock. The clock starts again at each
    boot, so the boot that covers the span is picked: the one whose lines there name the most of *mode_names* (the
    modes the record says started), the latest of equals."""
    boots, cur, last = [], [], -1
    for line in mode_log.splitlines():
        mm = LOGLINE.match(line)
        if not mm:
            continue
        ms = int(mm.group(1))
        if ms < last:
            boots.append(cur)
            cur = []
        last = ms
        cur.append((ms, mm.group(2), mm.group(3)))
    boots.append(cur)
    best, best_score = [], -1
    for boot in boots:
        if not boot or not (boot[0][0] <= hi and lo <= boot[-1][0] + 60000):
            continue
        part = [x for x in boot if lo <= x[0] <= hi]
        score = sum(1 for x in part if x[1].lower() in mode_names)
        if part and score >= best_score:
            best, best_score = part, score
    return best


def _int(v):
    v = (v or "").split("/")[0]
    return int(v) if v.lstrip("-").isdigit() else None


def _health(ev, text, unix, span_s):
    """The health samples (MODE_SDK.md "Health numbers") within the game, each one event."""
    if not text or unix <= 1000000000:
        return
    pending = None
    mode_cost = []

    def flush():
        if pending is None:
            return
        t, got = pending
        bits = []
        cpu, game = _int(got.get("cpu")), _int(got.get("game"))
        if cpu is not None:
            bits.append("processor %d%%" % round(cpu / 10.0) + (", the game %d%%" % round(game / 10.0)
                                                                 if game is not None else ""))
        temp = _int(got.get("temp"))
        if temp is not None:
            bits.append("%d °C" % round(temp / 1000.0))
        avail = _int(got.get("avail"))
        if avail is not None and avail >= 0:
            bits.append("%d MB memory free" % (avail // 1024))
        frame = (got.get("frame") or "").split("/")
        if len(frame) == 3 and frame[1].isdigit():
            bits.append("slowest frame %.0f ms" % (int(frame[1]) / 1000.0))
        for k, said in (("late", "late ticks"), ("xrun", "sound underruns"), ("slow", "slow frames")):
            v = _int(got.get(k))
            if v:
                bits.append("%d %s" % (v, said))
        detail = "\n".join(["%s=%s" % (k, v) for k, v in got.items() if k != "time"] + mode_cost)
        ev.add(t, "health", "Machine", ", ".join(bits) or "a sample", detail)
        if cpu is not None:
            ev.rows[-1].append(round(cpu / 10.0))

    for line in text.splitlines():
        a = line.split()
        if len(a) < 2 or a[0] not in ("s", "m") or not a[1].isdigit():
            continue
        at = int(a[1])
        if not unix - HEALTH_SLACK_S <= at <= unix + span_s + HEALTH_SLACK_S:
            continue
        if a[0] == "s":
            flush()
            got = {}
            for word in a[2:]:
                if "=" in word:
                    k, v = word.split("=", 1)
                    got[k] = v
            pending = ((at - unix) * 1000, got)
            mode_cost = []
        elif pending is not None:
            rest = line.split(None, 2)[2] if len(a) > 2 else ""
            name = rest.split(" name=", 1)[1].strip() if " name=" in rest else ""
            mode_cost.append("mode %s: %s" % (name, rest.split(" name=", 1)[0]))
    flush()


def _crash_fields(text):
    out = {}
    for line in text.splitlines():
        if not line.strip():
            break
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _crash_records(ev, crashes_files, unix, span_s, crashes):
    if unix <= 1000000000:
        return
    for name, text in sorted(crashes_files.items()):
        f = _crash_fields(text)
        at = _int(f.get("time"))
        if at is None or not unix - CRASH_SLACK_S <= at <= unix + span_s + CRASH_SLACK_S:
            continue
        what = f.get("summary") or f.get("signal") or "the crash record"
        if f.get("mode"):
            what += " (mode %s running)" % f["mode"]
        crashes.append("%s: %s" % (name, what))
        ev.add((at - unix) * 1000, "crash", name, what, "\n".join(text.splitlines()[:CRASH_LINES]))


def _from_trace(bundle, g, names, key):
    """A game of the input trace only (no flight record): switches by the game's id, the ball ends, the game over,
    and the mode log, all on the mode log's clock already."""
    from . import machine_replay as MRP
    ev = _Events()
    t0 = g.start_ms
    jj = MRP.swmap_of(g)
    by_id = names.get("switch_id", {})
    hit = set()
    balls = []
    changes, had = [], {}
    for line in g.lines:
        m = SW_LINE.match(line)
        if m:
            sid = int(m.group(3))
            name = (jj.get(sid) or (None, None, None, ""))[3] or by_id.get(sid) or "switch %d" % sid
            if int(m.group(1)) >= t0:
                hit.add(sid)
            ev.add(int(m.group(1)) - t0, "switch", name, "closed" if m.group(2) == "+" else "opened")
            continue
        m = BALL_LINE.match(line)
        if m:
            balls.append(int(m.group(1)))
            scores = [int(x) for x in m.group(4).split()]
            ev.add(int(m.group(1)) - t0, "mark", "Ball %s" % m.group(2), "ball %s ended (player %s), scores %s" % (
                m.group(2), m.group(3), "  ".join("{:,}".format(x) for x in scores if x)))
            for p, v in enumerate(scores, 1):
                if v != had.get(p, 0):
                    had[p] = v
                    ev.add(int(m.group(1)) - t0, "score", "Player %d" % p, "{:,}".format(v))
                    changes.append([int(m.group(1)) - t0, p, v])
            continue
        m = OVER_LINE.match(line)
        if m:
            ev.add(int(m.group(1)) - t0, "mark", "Game", "game over")
    ev.add(0, "mark", "Game", "game start")
    modes = collections.OrderedDict()
    for ms, tag, text in MRP.mode_log_part(bundle.mode_log, g):
        ev.add(ms - t0, "mode", "PAD" if tag == "pad" else tag, text)
        if tag != "pad":
            modes.setdefault(tag, {"starts": 0, "layer": False})
    span = (g.end_ms - t0) / 1000.0
    _health(ev, bundle.health, g.started, span)
    crashes = []
    _crash_records(ev, bundle.crashes, g.started, span, crashes)
    ev.rows.sort(key=lambda r: r[0])
    players = g.players
    summary = dict(seconds=g.seconds, finished=g.complete, players=players, scores=list(g.scores[:players]),
                   balls=len(balls), modes=[dict(name=n, starts=0, layer=False) for n in modes], refused=[],
                   never_hit=[], switches=0, crashes=crashes, faults=0)
    notes = ["This game was not recorded by the machine's game recorder: only its switches (from the input trace) "
             "and the mode log are shown."]
    if changes:
        notes.append("This game's scores were recorded at the end of each ball only.")
    return dict(key=key, origin=bundle.origin, title="%s %s" % (g.title, g.version), started=g.started,
                lo=-LEAD_MS, hi=g.end_ms - t0 + TAIL_MS, end_ms=g.end_ms - t0 if g.complete else None,
                events=ev.rows, details={}, summary=summary, scores=changes, notes=notes, source="trace")


# ---- as text ----------------------------------------------------------------------------------------------------

def _clock(ms):
    sign = "-" if ms < 0 else ""
    ms = abs(int(ms))
    m, rest = divmod(ms, 60000)
    return "%s%d:%02d.%03d" % (sign, m, rest // 1000, rest % 1000)


def export_text(tl, lo, hi, lanes=None, find=""):
    """The events of *tl* between *lo* and *hi* ms (on the lanes given, all when None; matching *find* when given)
    as plain text for a ticket or a message."""
    lanes = set(lanes) if lanes else {k for k, _l, _w in LANES}
    f = (find or "").strip().lower()
    started = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(tl["started"]))
               if tl.get("started", 0) > 1000000000 else "time not known")
    head = ["%s, game started %s (machine's clock), from %s" % (tl.get("title") or "A game", started, tl["origin"]),
            "Shown: %s to %s after the game's start%s" % (_clock(lo), _clock(hi),
                                                       (", matching \"%s\"" % find.strip()) if f else "")]
    out = []
    for t, lane, name, what, *_ in tl["events"]:
        if lo <= t <= hi and lane in lanes and (not f or f in ("%s %s" % (name, what)).lower()):
            out.append("%10s  %-12s %s: %s" % (_clock(t), LANE_NAMES.get(lane, lane), name, what))
    return "\n".join(head + [""] + (out or ["(nothing happened in this span)"])) + "\n"


# ---- for the page -----------------------------------------------------------------------------------------------

def page_state(tl):
    """What the page draws: the timeline less the bulk the page does not need."""
    return dict(key=tl["key"], origin=tl["origin"], title=tl["title"], started=tl["started"],
                started_text=(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(tl["started"]))
                              if tl["started"] > 1000000000 else ""),
                lo=tl["lo"], hi=tl["hi"], end_ms=tl["end_ms"], events=tl["events"],
                has_detail=sorted(tl["details"]), summary=tl["summary"], notes=tl["notes"], source=tl["source"],
                scores=tl["scores"],
                lanes=[{"id": k, "label": label, "help": h} for k, label, h in LANES])


def history_zip(bundle):
    """A logs zip of a game from this computer's copy (its history files only), for the Emulate tab's replay."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, blob in bundle.history.items():
            z.writestr(HISTORY_PREFIX + n, blob)
    return buf.getvalue()


# ---- for a mode's page in the mode maker ------------------------------------------------------------------------

def _mode_key(name):
    """A mode's name as the runtime marks it (mode_tryit._c_title: no quote or backslash), to compare."""
    return (name or "").replace("\\", "").replace('"', "'").strip().lower()


def _video_key(title):
    """PAD-1838: a video mode's title as the runtime marks it: the build's VM_TITLE (video_mode_build.source_text,
    printable ASCII, 40 characters at most, upper case), to compare."""
    from ..plugins.stern.video_mode_build import _c_text
    return _mode_key(_c_text(title).upper())


def games_with_mode(name, limit=20, video=False):
    """The recorded games on this computer that mode *name* started in, newest first:
    ``[{'mid', 'file', 'label', 'mode'}]`` ('mode': the name as the game recorded it), from every machine's copy of
    its history.  *video*: *name* is a video mode's title (the Video modes tab, PAD-1838)."""
    from . import machine_history
    want = _video_key(name) if video else _mode_key(name)
    if not want:
        return []
    try:
        mids = [m for m in os.listdir(machine_history.root())
                if os.path.isdir(os.path.join(machine_history.root(), m))]
    except OSError:
        return []
    labels = {}
    try:
        from . import machine_backups
        for m in machine_backups.known():
            labels[m["id"]] = m.get("address") or ""
    except Exception:                                  # noqa: BLE001 - only names the machine
        pass
    out = []
    for mid in mids:
        try:
            kept = machine_history.kept(mid)
        except Exception:                              # noqa: BLE001 - one machine's copy never stops the rest
            continue
        for e in kept:
            hit = next((n for n in e.get("modes") or [] if _mode_key(n) == want), None)
            if e.get("what") == "game" and hit is not None:
                g = dict(started=e.get("start") or 0, seconds=e.get("seconds") or 0, title=e.get("title") or "",
                         crash=bool(e.get("crash")), finished=e.get("finished", True), source="flight")
                label = _label(g)
                if labels.get(mid):
                    label += ", machine at %s" % labels[mid]
                if e.get("scores"):
                    label += ", scores " + "  ".join("{:,}".format(v) for v in e["scores"])
                out.append(dict(mid=mid, file=e["name"], label=label, started=g["started"], mode=hit))
    out.sort(key=lambda g: g["started"], reverse=True)
    return out[:limit]


# ---- switch and coil names --------------------------------------------------------------------------------------

#: where the emulator keeps a title's tables in PAD-Runtime, the base rig and each slot
RIG_ROOTS = ("/mnt/wsl/paddata/spike2/spike2root",) + tuple(
    "/mnt/wsl/paddata/spike2/padslots/%d/root" % n for n in range(1, 6))


def _names_file(title):
    from . import machine_history
    return os.path.join(os.path.dirname(machine_history.root()), "machine_names", re.sub(r"[^\w.-]", "_", title)
                        + ".json")


def tables_for(title):
    """A folder with *title*'s emulator tables this computer can read, or '': those of an emulator game running now,
    else any the emulator left in PAD-Runtime (``wsl -l --running`` reads empty from some processes, so the tables
    are just tried)."""
    from . import machine_health, wsl_disk
    try:
        d = machine_health.tables_dir(title)
        if d or not title:
            return d
        if "pad-runtime" in (wsl_disk._lxss_names() or ()):
            for r in RIG_ROOTS:
                d = machine_health._win_path("PAD-Runtime", r + "/dump/tables/" + title)
                if os.path.isfile(os.path.join(d, "switch_list.txt")):
                    return d
    except Exception:                                  # noqa: BLE001 - names and pictures are a nicety
        pass
    return ""


def _bare_title(session):
    return FR.game_name(session)[0] or session.title


def names_of(bundle, key):
    """The switch and coil names for game *key*: from its emulator rig's own tables when it was played on one, else
    as :func:`names_for` finds them."""
    b, _key = part_of(bundle, key)
    title = ""
    sessions = b.sessions()
    if _key.startswith("f"):
        try:
            title = _bare_title(sessions[int(_key[1:].split(".")[0])])
        except (IndexError, ValueError):
            pass
    # PAD-2490: another maker's game brings its switches' names, and has no board or coil to look up
    mine = next((s for s in reversed(sessions) if trace_record.maker_of(s)
                 and (not title or _bare_title(s) == title)), None)
    if mine is not None:
        return {"switch": trace_record.names_of(mine), "coil": {}, "own": True}
    title = title or next((t for t in map(_bare_title, sessions) if t), "")
    files = b.tables.get(title) if title else None
    if files is None and title and _bare_title(sessions[-1]) == title:
        files = b.tables.get("game")               # a Spike 3 rig keeps the tables of the game it ran last
    if files:
        with tempfile.TemporaryDirectory(prefix="pad-names-") as d:
            for n, blob in files.items():
                with open(os.path.join(d, os.path.basename(n)), "wb") as f:
                    f.write(blob)
            names = FR.names(d)
        if names["switch"]:
            return names
    return names_for(title)


def names_for(title):
    """*title*'s switch and coil names (flight_record.names): from an emulator game running now, else the copy this
    computer kept the last time it found them, else the emulator's tables in PAD-Runtime when it is installed
    (``wsl -l --running`` reads empty from some processes, so the tables are just tried). Found ones are kept, so a game opened later, with no emulator, still reads by name."""
    import json
    from . import machine_health
    empty = {"switch": {}, "coil": {}}
    if not title:
        return empty
    names = empty
    try:
        names = machine_health.names_for_title(title)
    except Exception:                                  # noqa: BLE001 - names are a nicety
        pass
    path = _names_file(title)
    if not names["switch"]:
        try:
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
            return {k: {tuple(int(x) for x in key.split("/")): v for key, v in got.get(k, {}).items()}
                    for k in ("switch", "coil")}
        except (OSError, ValueError, AttributeError):
            pass
        d = tables_for(title)
        if d:
            names = FR.names(d)
    if names["switch"]:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({k: {"%d/%d" % key: v for key, v in names[k].items()} for k in ("switch", "coil")}, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    return names
