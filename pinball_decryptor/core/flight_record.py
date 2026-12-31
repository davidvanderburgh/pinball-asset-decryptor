"""The machine's flight recorder, read on the PC (PAD-1787).

pad-rec.so (``resources/remote/pad-rec.c``) runs in the game on a Spike 2 machine, copies everything the game
sends to and reads from its node boards, and writes events to the machine's game history (PAD-1790): one file a
game in ``/dump/pad_history``, holding switch edges, coil commands, board faults, lamp and other frames that
changed, and the marks PAD's mode runtime adds (a game's start and end, each ball's end and the scores, the game's
own switch ids, the modes). core/machine_history.py collects the files to the PC; Grab logs brings them too. This
reads them.

A history file is named ``<unix time>-<nnn>.<ending>``: ``.part`` while it is written, ``.rec`` once done, ``.crash``
when the game crashed in it, ``.cut`` when the power went (or the game was killed) before it was done. Each one
starts with its own session record, so every file reads on its own.

The format is fixed-size records, 16 bytes each, little endian: ``u32 ms, u8 kind, u8 node, u16 id, u32 a, u32 b``.
A file is one or more sessions (a game process each), each opening with a SESSION or SESSION_CONT record. The kinds
are below; pad-rec.c's header says the same.

PAD-1796: on a Spike 3 machine the same file comes from pad-rec.so's 64-bit build. The node boards sit behind the
bridge (/dev/ttyAMA5), and their exchanges are recorded as Spike 2's are, by board. Two sources are Spike 3's own:
node 0x40 (:data:`SPI_NODE`) is the cabinet buttons the CPU board reads over SPI (bit i is the title's switch at
node 0, index i + 8), and node 0xff (:data:`BRIDGE_NODE`) is the bridge itself: its own commands and its faults.
"""
from __future__ import annotations

import collections
import re
import struct
from dataclasses import dataclass, field

MAGIC = 0x52444150                      # "PADR"
FORMAT = 1
#: PAD-1790: the machine's game history: one file a game (pad-rec.c's HIST_DIR)
HISTORY_DIR = '/dump/pad_history'
HISTORY_NAME = re.compile(r'^(\d{10})-(\d{3})\.(part|rec|crash|cut)$')
#: the two files of PAD-1787's first recorder: moved into the history by the first PAD-1790 one that runs
REMOTE_FILES = ('/dump/pad_flight.1', '/dump/pad_flight')   # oldest first
STATUS_FILE = '/run/pad-rec.now'
#: PAD-1796: Spike 3's own sources (pad-rec.c SPI_NODE; 0xff the bridge)
SPI_NODE, BRIDGE_NODE = 0x40, 0xff
#: a Spike 3 title's tables list SPI bit i as node 0, index i + 8
SPI_TABLE_OFFSET = 8

SESSION, TEXT, SESSION_CONT = 0x01, 0x02, 0x03
SWITCH, SWSTATE = 0x10, 0x11
COIL = 0x20
OUT, DATA, REPLY = 0x30, 0x31, 0x32
FAULT, FAULTS = 0x40, 0x41
MARK, SCORE, SWMAP, SWID = 0x60, 0x61, 0x62, 0x63
STATS, CENSUS = 0x70, 0x71

COIL_WHAT = {1: 'fire', 2: 'fire by rule', 3: 'off'}
FAULT_WHAT = {1: 'no answer', 2: 'short answer', 3: 'bad checksum', 4: 'error status', 5: 'retry',
              6: 'answered again', 7: 'lost frames (the board said so)'}
#: K_MARK's node byte: what the mode runtime marked
MARKS = {1: 'game start', 2: 'game over', 3: 'ball start', 4: 'ball end', 5: 'tilt', 6: 'slam tilt',
         7: 'tech alert', 8: 'mode start', 9: 'mode stop', 10: 'refused', 11: 'player up',
         12: 'crash', 13: 'hang', 14: 'hang over', 15: 'seed', 16: 'player',
         17: 'mode result', 18: 'game type'}
MARK_GAME_START, MARK_GAME_OVER, MARK_BALL_START, MARK_BALL_END = 1, 2, 3, 4
MARK_PLAYER_UP = 11
#: PAD-1824: the seed of a game's random picks (id), at its start (a = 1) or a new one in it
MARK_SEED = 15
#: PAD-2341: who player `id` is (the mark's text), known from `a`: their Insider login (32 hex digits), the initials
#: they entered for a high score (after the game over), or the login's own name
MARK_PLAYER = 16
PLAYER_LOGIN, PLAYER_INITIALS, PLAYER_NAME = 0, 1, 2
#: PAD-2718: how a run of a mode of the card's own went (the mark's text is its name): :func:`mode_result`; and what kind
#: of game it was (the text: the score feed's game_type), written as the game ends
MARK_MODE_RESULT, MARK_GAME_TYPE = 17, 18
STAT_LOST, STAT_COST, STAT_WRITTEN, STAT_THROTTLED, STAT_HISTORY = 1, 2, 3, 4, 5
#: STAT_HISTORY's b: whether the history is written (a: the records skipped while it is not)
HISTORY_STATE = {0: 'recording', 1: 'off', 2: 'paused: the card is nearly full', 3: 'paused: no history folder'}
TEXT_TAGS = {'V': 'recorder', 'E': 'game program', 'G': 'game', 'M': 'mode', 'A': 'tech alert', 'R': 'refused',
             'P': 'player'}
#: these texts name the MARK that follows them (a mode's name, a player's), so they go on that mark, not the session
MARK_TEXT_TAGS = ('M', 'R', 'A', 'P')

_REC = struct.Struct('<IBBHII')


@dataclass
class Event:
    ms: int
    kind: int
    node: int
    id: int
    a: int
    b: int
    data: bytes = b''                    # an OUT or REPLY frame's bytes (from its DATA records)
    text: str = ''                       # a MARK's text, when the runtime gave one


@dataclass
class Session:
    start: int                           # unix time the game opened the bus
    continued: bool                      # carried on from the file before
    texts: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def program(self):
        return self.texts.get('E', '')

    @property
    def title(self):
        """The game's folder name (godzilla_le), from its program path, or ''."""
        parts = self.program.strip('/').split('/')
        return parts[-2] if len(parts) >= 2 else ''


class FormatError(ValueError):
    pass


def parse(data: bytes) -> list[Session]:
    """Every session in one file's bytes. A torn last record (the game stopped mid-write) is left out."""
    sessions: list[Session] = []
    cur = None
    parts: dict = collections.defaultdict(dict)
    pending: dict = {}                   # a MARK's text, in parts, until the mark comes
    n = len(data) // 16
    if n and data[4] not in (SESSION, SESSION_CONT):
        raise FormatError('not a flight record: it does not start with a session')
    last = None
    for i in range(n):
        ms, kind, node, rid, a, b = _REC.unpack_from(data, i * 16)
        if kind in (SESSION, SESSION_CONT):
            if a != MAGIC:
                raise FormatError(f'record {i} is a session without the magic number')
            if node > FORMAT:
                raise FormatError(f'flight record format {node} is newer than this app reads ({FORMAT})')
            _join_texts(cur, parts)
            cur = Session(start=b, continued=kind == SESSION_CONT)
            sessions.append(cur)
            parts = collections.defaultdict(dict)
            pending = {}
            last = None
            continue
        if kind == TEXT:
            raw = struct.pack('<II', a, b).split(b'\0')[0]
            if chr(node) in MARK_TEXT_TAGS:
                if rid == 0:
                    pending = {}
                pending[rid] = raw.decode('utf-8', 'replace')
            else:
                parts[chr(node)][rid] = raw.decode('utf-8', 'replace')
            continue
        if kind == DATA:
            if last is not None and last.kind in (OUT, REPLY):
                rec = data[i * 16:i * 16 + 16]
                last.data += rec[0:4] + rec[5:16]
            continue
        if kind == STATS:
            cur.stats[rid] = (a, b)
        ev = Event(ms, kind, node, rid, a, b)
        if kind == MARK and pending:
            ev.text = ''.join(pending[k] for k in sorted(pending))
            pending = {}
        cur.events.append(ev)
        last = ev
    _join_texts(cur, parts)
    for s in sessions:
        for e in s.events:
            if e.kind in (OUT, REPLY):
                e.data = e.data[:e.id >> 8]
    return sessions


def _join_texts(session, parts):
    if session is None:
        return
    for tag, bits in parts.items():
        session.texts[tag] = session.texts.get(tag, '') + ''.join(bits[k] for k in sorted(bits))


def read_files(blobs) -> list[Session]:
    """Sessions from several files' bytes (oldest first: ``.1`` then the file itself), a continued session
    joined to the one it carries on."""
    out: list[Session] = []
    for blob in blobs:
        for s in parse(blob):
            if s.continued and out and out[-1].start == s.start:
                out[-1].events.extend(s.events)
                out[-1].stats.update(s.stats)
                for k, v in s.texts.items():
                    out[-1].texts.setdefault(k, v)
            else:
                out.append(s)
    return out


# ---- what a session holds ---------------------------------------------------------------------------------------

def switch_counts(session: Session) -> collections.Counter:
    """Edges per (node, bit) from the bus."""
    return collections.Counter((e.node, e.id) for e in session.events if e.kind == SWITCH)


def coil_counts(session: Session, what=(1, 2)) -> collections.Counter:
    """Commands per (node, coil index): fires by default (``what`` = (3,) for the offs)."""
    return collections.Counter((e.node, e.id) for e in session.events if e.kind == COIL and e.a & 0xff in what)


def faults(session: Session) -> list[Event]:
    return [e for e in session.events if e.kind in (FAULT, FAULTS)]


def games(session: Session) -> list[dict]:
    """The games the mode runtime marked: start/end ms, ball ends with the scores at each."""
    out, cur, scores = [], None, {}
    for e in session.events:
        if e.kind == SCORE:
            scores[e.node] = e.a | e.b << 32
        elif e.kind == MARK and e.node == MARK_GAME_START:
            cur = {'start_ms': e.ms, 'end_ms': None, 'players': 0, 'balls': [], 'scores': []}
            scores = {}
            out.append(cur)
        elif e.kind == MARK and e.node == MARK_BALL_END and cur is not None:
            cur['balls'].append({'ms': e.ms, 'ball': e.id, 'player': e.a, 'scores': [scores.get(p, 0) for p in
                                                                                     range(1, 5)]})
        elif e.kind == MARK and e.node == MARK_GAME_OVER and cur is not None:
            cur['end_ms'] = e.ms
            cur['scores'] = [scores.get(p, 0) for p in range(1, 5)]
            cur = None
    return out


def player_said(e: Event) -> str:
    """A :data:`MARK_PLAYER` record in words."""
    if e.a == PLAYER_LOGIN:
        return 'signed in to Insider Connected'
    return ('initials entered: %s' if e.a == PLAYER_INITIALS else 'name typed on the phone: %s') % e.text


def mode_result(e: Event) -> tuple:
    """``(player, won, points)`` of a :data:`MARK_MODE_RESULT` record."""
    return e.id & 0xff, bool(e.id & 0x100), e.a | e.b << 32


def result_said(e: Event) -> str:
    """A :data:`MARK_MODE_RESULT` record in words."""
    player, won, points = mode_result(e)
    return 'player %d %s %s: %s points' % (player, 'won' if won else 'did not win', e.text or 'a mode', f'{points:,}')


def switch_ids(session: Session) -> dict:
    """{(node, bit): (switch id, polarity)} from the runtime's SWMAP records (PAD-1813): the switch's board and bit on
    the bus, and its descriptor's polarity word, which says which level is closed."""
    return {(e.node, e.a & 0xff): (e.id, e.a >> 8 & 0xffff) for e in session.events if e.kind == SWMAP}


def game_name(session: Session) -> tuple[str, str]:
    """(title, version) the runtime named with its switch map (a 'G' text: "godzilla_le 1.16"), or ('', '')."""
    bits = session.texts.get('G', '').split()
    return (bits[0], bits[1]) if len(bits) >= 2 else ('', '')


def clock_shift(session: Session):
    """The runtime's clock (mode.log's) less the recorder's, from the marks the runtime stamps with its own (PAD-1813:
    a MARK's b), or None when none is (an older runtime, or none at all). The median of them: both clocks are the
    machine's monotonic one, so they differ only by when each started."""
    shifts = sorted(e.b - e.ms for e in session.events
                    if e.kind == MARK and e.b and e.node in _RUNTIME_MARKS)
    return shifts[len(shifts) // 2] if shifts else None


#: the marks the runtime makes (the recorder's own crash and hang marks use b for something else)
_RUNTIME_MARKS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
#: the edges the input trace keeps before a game's start (the runtime's TRACE_LEAD_MS): the Start press and before
LEAD_MS = 15000


def switch_closed(level: int, polarity: int) -> bool:
    """Whether a switch is closed, by its bit's level on the bus, as the runtime's input trace has it: the polarity
    word's bit 2 set = active high, clear = active low (proven on the rig: every edge of a game the same)."""
    return level == (1 if polarity & 4 else 0)


def trace_text(session: Session, title: str = '', version: str = '') -> str:
    """The session's games written as the mode runtime writes its input trace (``machine_replay.games_in`` reads it),
    from the bus: each switch edge the runtime's SWMAP names becomes ``[sw] <ms> ms +<id>h`` / ``-<id>h`` in mode.log's
    clock, the switches closed at the start a ``[swstate]`` line, the runtime's marks the start, ball end and game over
    lines with their scores. *title* / *version* stand in when the record does not name the game. '' when the session
    cannot be read that way: no switch map or no clock (an older runtime), or no game in it."""
    swmap = switch_ids(session)
    shift = clock_shift(session)
    if not swmap or shift is None:
        return ''
    t, v = game_name(session)
    title, version = t or title or session.title, v or version or '?'
    count = max(m[0] for m in swmap.values()) + 1
    levels: dict = {}
    edges: list = []                     # (recorder ms, id, closed), every mapped switch's edge in the session
    lines: list = []
    scores: dict = {}
    game = None
    said = None                          # the switches the runtime said were closed, just before a game's start

    def closed_now():
        if said is not None:             # the runtime's own list (PAD-1813): the CPU board's switches are on no bus
            return sorted(said)
        return sorted(sid for key, (sid, pol) in swmap.items()
                      if key in levels and switch_closed(levels[key], pol))

    def score_text():
        return ' '.join(str(scores.get(p, 0)) for p in range(1, 5))

    # in time order: the recorder files the runtime's marks when it next takes them, so a bus edge of the same moment
    # can come before a mark it follows (a stable sort: the switch list the runtime sends with a game's start stays
    # ahead of that start)
    for e in sorted(session.events, key=lambda e: e.ms):
        if e.kind == SWSTATE:
            bits = e.a | e.b << 32
            for bit in range(64):
                levels[(e.node, bit)] = bits >> bit & 1
        elif e.kind == SWITCH:
            levels[(e.node, e.id)] = e.a
            m = swmap.get((e.node, e.id))
            if m:
                edge = (e.ms, m[0], switch_closed(e.a, m[1]))
                edges.append(edge)
                if game is not None:
                    lines.append('[sw] %d ms %s%dh' % (e.ms + shift, '+' if edge[2] else '-', edge[1]))
        elif e.kind == SWID and e.a == 1:
            said = (said or []) + [e.id]
        elif e.kind == SCORE:
            scores[e.node] = e.a | e.b << 32
        elif e.kind == MARK and e.node == MARK_GAME_START:
            ms = e.ms + shift
            game = e.id
            scores = {}
            lines.append('[trace] %d ms game %d start at %d - %s %s, switches 1..%d' % (ms, game, e.a, title, version,
                                                                                     count))
            lines.append('[swstate] %d ms closed %s' % (ms, ','.join(str(i) for i in closed_now())))
            said = None
            lines += ['[sw] %d ms %s%dh' % (t0 + shift, '+' if c else '-', sid)
                      for t0, sid, c in edges if e.ms - LEAD_MS <= t0 < e.ms]
        elif e.kind == MARK and e.node == MARK_SEED and game is not None:
            lines.append('[picks] %d ms seed %08x' % (e.ms + shift, e.id))   # PAD-1824: the game's random picks
        elif e.kind == MARK and e.node == MARK_BALL_END and game is not None:
            lines.append('[trace] %d ms ball_end %d player %d scores %s' % (e.ms + shift, e.id, _signed(e.a),
                                                                          score_text()))
        elif e.kind == MARK and e.node == MARK_GAME_OVER and game is not None:
            lines.append('[trace] %d ms game %d over scores %s' % (e.ms + shift, game, score_text()))
            game = None
    return '\n'.join(lines) + '\n' if lines else ''


def _signed(u: int) -> int:
    return u - (1 << 32) if u >= 1 << 31 else u


def cost(session: Session) -> dict:
    """The recorder's own numbers at its last write: what it cost the game and the card."""
    lost, dropped = session.stats.get(STAT_LOST, (0, 0))
    copy_us, thread_us = session.stats.get(STAT_COST, (0, 0))
    written, writes = session.stats.get(STAT_WRITTEN, (0, 0))
    throttled, bus = session.stats.get(STAT_THROTTLED, (0, 0))
    skipped, state = session.stats.get(STAT_HISTORY, (0, 0))
    last = max((e.ms for e in session.events), default=0)
    return {'ms': last, 'bus_bytes': bus, 'lost_bytes': lost, 'dropped_records': dropped, 'copy_us': copy_us,
            'thread_us': thread_us, 'written_bytes': written, 'writes': writes, 'throttled': throttled,
            'history_skipped': skipped, 'history': HISTORY_STATE.get(state, 'state %d' % state)}


#: bumped when :func:`summary` says more, so a kept index is read again (2: 'modes', PAD-1792)
SUMMARY_VERSION = 2


def summary(blob: bytes, name: str = '') -> dict:
    """One history file in a line of the index (PAD-1790): when its game started, how long it ran, the players and
    scores, which game and build ran, and how the file ended.  A file without a game (the machine on in attract,
    a game process that never started one) is a ``'session'``; a file that does not read is ``'unreadable'``."""
    m = HISTORY_NAME.match(name or '')
    out = {'name': name, 'size': len(blob), 'ending': m.group(3) if m else '', 'what': 'session',
           'start': int(m.group(1)) if m else 0, 'seconds': 0, 'players': 0, 'scores': [], 'games': 0,
           'balls': 0, 'title': '', 'build': '', 'crash': bool(m and m.group(3) == 'crash'), 'faults': 0,
           'modes': [], 'v': SUMMARY_VERSION}
    try:
        sessions = parse(blob)
    except (FormatError, struct.error) as e:
        out.update(what='unreadable', error=str(e))
        return out
    if not sessions:
        return out
    first = sessions[0]
    out['title'] = next((s.title for s in sessions if s.title), '')
    out['build'] = next((s.texts['G'] for s in sessions if s.texts.get('G')), '')
    span = max((e.ms for s in sessions for e in s.events), default=0)
    out['start'] = first.start or out['start']
    out['seconds'] = span // 1000
    found = [(s, g) for s in sessions for g in games(s)]
    out['games'] = len(found)
    out['faults'] = sum(len(faults(s)) for s in sessions)
    out['crash'] = out['crash'] or any(e.kind == MARK and e.node == 12 for s in sessions for e in s.events)
    # PAD-1792: the modes that started, for a mode's page in the mode maker ("the recorded games it ran in")
    out['modes'] = sorted({e.text for s in sessions for e in s.events if e.kind == MARK and e.node == 8 and e.text})
    if found:
        s, g = found[0]
        out['what'] = 'game'
        out['start'] = s.start + g['start_ms'] // 1000
        end = g['end_ms'] if g['end_ms'] is not None else span
        out['seconds'] = max(0, (end - g['start_ms']) // 1000)
        out['finished'] = g['end_ms'] is not None
        scores = g['scores'] or (g['balls'][-1]['scores'] if g['balls'] else [])
        players = max([b['player'] for b in g['balls'] if 1 <= b['player'] <= 4] +
                      [i + 1 for i, v in enumerate(scores) if v], default=0)
        players = max(players, 1)                  # a game that started has a player, even cut before a ball ended
        out['players'] = players
        out['scores'] = list(scores[:players])
        out['balls'] = len(g['balls'])
    return out


def board(node: int) -> str:
    """What a record's node is, in words."""
    if node == SPI_NODE:
        return 'cabinet buttons'
    if node == BRIDGE_NODE:
        return 'bridge'
    return f'board {node}'


def _switch_name(names, node, bit):
    sw = names.get('switch', {})
    if node == SPI_NODE:
        return sw.get((0, bit + SPI_TABLE_OFFSET)) or sw.get((node, bit), '')
    return sw.get((node, bit), '')


def describe(e: Event, names=None) -> str:
    """One event in words. *names* (optional): {'switch': {(node, bit): name}, 'coil': {(node, idx): name}}."""
    names = names or {}
    t = f'{e.ms / 1000:9.3f}s'
    if e.kind == SWITCH:
        n = _switch_name(names, e.node, e.id)
        return f'{t} switch {board(e.node)} bit {e.id}{" " + n if n else ""}: level {e.a}'
    if e.kind == SWSTATE:
        return f'{t} switches on {board(e.node)} as first seen: {e.b:08x}{e.a:08x}'
    if e.kind == COIL:
        n = names.get('coil', {}).get((e.node, e.id), '')
        what = COIL_WHAT.get(e.a & 0xff, '?')
        extra = ''
        if e.a & 0xff == 1:
            extra = f' (power {e.a >> 8 & 0xff}/{e.a >> 16 & 0xff}, time {e.b & 0xffff}/{e.b >> 16} board ticks)'
        return f'{t} coil {board(e.node)} #{e.id}{" " + n if n else ""}: {what}{extra}'
    if e.kind == FAULT:
        detail = ''
        if e.a in (1, 2):
            detail = f' (got {e.b & 0xffff} of {e.b >> 16} bytes)'
        elif e.a == 4:
            detail = f' (status {e.b:#04x})'
        return f'{t} {board(e.node)} command {e.id:#04x}: {FAULT_WHAT.get(e.a, e.a)}{detail}'
    if e.kind == FAULTS:
        return f'{t} {board(e.node)}: {e.a} more "{FAULT_WHAT.get(e.id, e.id)}" in the minute before'
    if e.kind in (OUT, REPLY):
        who = 'sent to' if e.kind == OUT else 'answer from'
        return f'{t} {who} {board(e.node)} command {e.id & 0xff:#04x}: {e.data.hex()}'
    if e.kind == MARK:
        return f'{t} {MARKS.get(e.node, "mark " + str(e.node))}{" " + e.text if e.text else ""} {e.id} {e.a} {e.b}'
    if e.kind == SCORE:
        return f'{t} player {e.node} score {e.a | e.b << 32:,}'
    if e.kind == SWID:
        return f'{t} game switch {e.id} {"closed" if e.a else "opened"}'
    if e.kind == SWMAP:
        return (f'{t} game switch {e.id} is board {e.node} bit {e.a & 0xff}, '
                f'closed when {"high" if e.a >> 8 & 4 else "low"}')
    return f'{t} kind {e.kind:#04x} node {e.node} id {e.id} {e.a} {e.b}'


# ---- names, on the PC -------------------------------------------------------------------------------------------

def _emu_tools():
    import os
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    tools = os.path.normpath(os.path.join(here, '..', '..', 'tools', 'spike2_emu'))
    if os.path.isdir(tools) and tools not in sys.path:
        sys.path.append(tools)
    return tools


def names(tables_dir) -> dict:
    """{'switch': {(node, bit): name}, 'coil': {(node, index): name}} from a title's built tables (the folder
    mktables.py writes: switch_list.txt, device_xy.txt). Missing tables give empty maps; the record still reads
    by board and bit. Names are looked up here, never on the machine."""
    import os
    out = {'switch': {}, 'coil': {}}
    if not tables_dir:
        return out
    try:
        with open(os.path.join(tables_dir, 'switch_list.txt'), encoding='utf-8', errors='replace') as f:
            for line in f:
                bits = line.split(None, 4)
                if len(bits) == 5 and bits[2].lstrip('-').isdigit() and bits[3].lstrip('-').isdigit():
                    node, bit = int(bits[2]), int(bits[3])
                    if node >= 0 and bit >= 0:
                        out['switch'][(node, bit)] = bits[4].strip()
    except OSError:
        pass
    _emu_tools()
    try:
        import coilmap
        for c in coilmap.for_game(tables_dir):
            if c.get('node') is not None and c.get('index') is not None:
                out['coil'].setdefault((c['node'], c['index']), c['name'])
    except Exception:                    # an odd table must not stop the record being read
        pass
    return out
