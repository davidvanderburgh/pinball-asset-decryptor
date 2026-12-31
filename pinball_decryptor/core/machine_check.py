"""Check this machine (PAD-1793): read a machine's recorded games, crashes and health numbers and say what is wrong.

David, 2026-12-01: "be able to diagnose effortlessly if there is an issue with any custom software mod or otherwise".

Every check is a small rule over the evidence (:class:`Evidence`): the game history files the machine recorded
(core/flight_record.py reads them), the crash records and hangs, the health numbers every 10 s and the machine's
report (card space, Wi-Fi). A rule gives :class:`Finding` s. Each one says whose it most likely is first:

- ``ours``: PAD's own software. A crash or hang in PAD's mode library or an add-on, a mode that is slow or keeps
  memory, a fault that comes only in games where one of PAD's modes ran.
- ``game``: the game's own code or its settings. A crash in the game's code.
- ``machine``: the machine itself. A switch that stopped working, stuck closed or chatters, a ball eject that
  brings no ball, a node board that stops answering, heat, a full card, weak Wi-Fi.

Nothing here is certain, and the wording never says it is: "most likely", with the evidence shown (the games and
the moments in them, as the record's own lines).

The rules that need to know which switch follows which coil read the title's switch and coil names (the tables
the emulator builds from the game's image); a title without them skips those rules and says so.

PAD-2568: a Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American or Dutch Pinball machine is checked by the
same rules. Its games are flight records made from its input trace (core/trace_record.py), which hold every switch,
ball and mode but no coil, no board fault and no crash; the crashes come from the runtime's own pad_crash.log. A check
such a machine keeps nothing for says why (:data:`NOT_KEPT`), never OK.
"""
from __future__ import annotations

import collections
import io
import os
import re
import time
import zipfile
from dataclasses import dataclass, field

from . import flight_record as fr, trace_history, trace_record

OURS, GAME, MACHINE = 'ours', 'game', 'machine'
WHOSE_WORDS = {OURS: "PAD's software", GAME: 'The game', MACHINE: 'The machine'}
#: how bad: 3 needs fixing, 2 worth a look, 1 a note
SERIOUS, LOOK, NOTE = 3, 2, 1

#: a crash mark's b (pad-rec.c cr_kind_words): whose code the crash was in
CRASH_WHOSE = {0: 'no code', 1: "PAD's mode library", 2: 'a PAD add-on', 3: "the game's own code",
               4: 'a system library', 5: "a hook's trampoline"}
CRASH_OURS = (1, 2, 5)
MARK_TILT, MARK_MODE_START, MARK_MODE_STOP, MARK_REFUSED = 5, 8, 9, 10
MARK_CRASH, MARK_HANG, MARK_HANG_OVER = 12, 13, 14

# ---- thresholds (each rule's test pins its own) ----------------------------------------------------------------
#: a switch counts as part of play when it changed in at least this share of the games before, and this often
QUIET_BEFORE_SHARE = 0.8
QUIET_BEFORE_EDGES = 4
#: ... and the games before must be this many
QUIET_BEFORE_GAMES = 3
#: a switch silent (or held closed) in this many of the newest games in a row, each at least this long
QUIET_GAMES = 3
STUCK_GAMES = 2
QUIET_MIN_S = 60
#: chatter: a burst is this many edges, each this close to the one before; this many bursts in a game
CHATTER_GAP_MS = 5
CHATTER_EDGES = 4
CHATTER_BURSTS = 3
#: an eject's ball is looked for this long after the coil fires
EJECT_FOLLOW_MS = 4000
EJECT_MISSES = 2
#: a mode is slow when its longest call passes this, or this share of its calls pass 2 ms
SLOW_MAX_US = 16000            # a call this long, in 2+ of the 10 s samples (one alone: a busy moment, PAD-1793 sweep)
SLOW_SPIKES = 2
SLOW_ONCE_US = 50000           # or once this long: three frames, a stutter a player sees
EMU_SLOW_US = 500000           # on an emulator rig (slower, shared with other rigs): only a call this long counts
SLOW_OVER_SHARE = 0.05
#: a mode keeps memory when what it keeps grows by this much over the samples
HEAP_GROWS = 4 << 20
#: heat (m°C)
HOT_MC, VERY_HOT_MC = 85000, 95000
#: a card is full under this share of its size free, or this many kB
FULL_SHARE, FULL_KB = 0.03, 20 * 1024
#: Wi-Fi weaker than this (dBm) is weak
WEAK_DBM = -75
WIFI_DROPS = 3
#: a fault comes only with a mode when it is in this many games with it and none of this many without
WITH_MODE_GAMES, WITHOUT_MODE_GAMES = 2, 2
REFUSED_GAMES = 3                # a mode held back in this many games, and started in none

#: PAD-2568: what a check says on a machine that keeps nothing for it. Stern's recorder keeps all of these
NOT_KEPT = {
    'hangs': "this machine doesn't note them",
    'with-mode': "this machine's games don't say when one crashed",
    'mode-cost': "this machine doesn't measure it",
    'refused': "this machine's games don't say when a mode was held back",
    'boards': "this machine doesn't note their faults",
    'ejects': "this machine's games don't say when a coil fired",
}
#: the makers whose recording is fine enough to show a flicker of a few ms: Jersey Jack's looks every 2 ms. The others
#: note a switch when the game's program gets to it, so what is a burst there may be the program catching up
FINE_MAKERS = ('jjp',)
#: these makers' game runs from a drive of its own; the system's ("/") is full from the factory and never written
OWN_DRIVE = ('spooky', 'ap', 'dp')
#: a small drive is judged by its share only: a maker's settings partition can be smaller than FULL_KB's worth of room
SMALL_DRIVE_KB = 400 * 1024
#: a Wi-Fi signal given in percent (nmcli) is weak from here down: about WEAK_DBM
WEAK_PCT = 40
#: PAD's own files, as a maker's crash log names them
OUR_FILES = re.compile(r'\b(libjjpmodes|jjpmodes|padvm|padgd|padunity|padgate|padmodes|pad_modes|PadModes)', re.I)

MOMENT_LINES = 8
MOMENTS = 5


@dataclass
class Game:
    """One game (or one session without a game) of the history."""
    name: str                                 # the history file's name, or a label
    sessions: list
    start: int = 0                            # unix time on the machine's clock
    seconds: int = 0
    title: str = ''
    ending: str = ''                          # rec, crash, cut, part
    runtime: bool = False                     # PAD's mode library was in this game
    modes: set = field(default_factory=set)   # the PAD modes that ran in it
    label: str = ''
    what: str = 'game'                        # flight_record.summary's: 'game', or 'session' (no game start marked)

    @property
    def played(self):
        """A game was played in it: one the runtime marked, or a recording without PAD's runtime (the stock game
        marks nothing, so it may be one). A recording where the runtime ran and marked no game start is the
        machine on in attract or booting: not counted as a game, and not judged for its switches."""
        return self.what == 'game' or not self.runtime


@dataclass
class Evidence:
    games: list = field(default_factory=list)          # oldest first
    crashes: list = field(default_factory=list)        # one dict a crash record (crash-NN.txt)
    hangs: str = ''                                    # hangs.log
    health: list = field(default_factory=list)         # the health file's lines, oldest first
    report: str = ''                                   # report.txt (Grab logs) or the status answer
    names: dict = field(default_factory=dict)          # flight_record.names(): switch and coil names
    source: str = ''                                   # in words: where it came from
    shift: int = 0                                     # seconds to add to the machine's clock for this PC's
    note: str = ''                                     # what could not be read, in words
    emulated: bool = False                             # from an emulator rig: its timings are not the machine's
    maker: str = ''                                    # whose machine recorded it, '' for a Stern
    crash_log: bool = False                            # another maker's crash log was read (it may hold no crash)


@dataclass
class Finding:
    rule: str
    whose: str
    level: int
    title: str
    seen: str
    means: str
    moments: list = field(default_factory=list)        # {'game', 'label', 'at', 'lines'}

    def __post_init__(self):
        self.title = self.title[:1].upper() + self.title[1:]
        self.seen = self.seen[:1].upper() + self.seen[1:]

    def as_dict(self):
        return {'rule': self.rule, 'whose': self.whose, 'whose_words': WHOSE_WORDS[self.whose],
                'level': self.level, 'title': self.title, 'seen': self.seen, 'means': self.means,
                'moments': self.moments}


# ---- reading the evidence ---------------------------------------------------------------------------------------

def _game_of(name, blob):
    try:
        sessions = fr.parse(blob)
    except (fr.FormatError, Exception):                # noqa: BLE001 - a file that does not read is left out
        return None
    if not sessions:
        return None
    s = fr.summary(blob, name)
    g = Game(name=name, sessions=sessions, start=s.get('start') or 0, seconds=s.get('seconds') or 0,
             title=s.get('title') or '', ending=s.get('ending') or '', what=s.get('what') or 'game')
    for se in sessions:
        if se.texts.get('G') or fr.switch_ids(se):
            g.runtime = True
        for e in se.events:
            if e.kind == fr.MARK and e.node == MARK_MODE_START and e.text:
                g.modes.add(e.text)
            if e.kind == fr.MARK and e.node in (1, 2, 3, 4, 8, 9, 10, 11):
                g.runtime = True
    return g


def parse_crash(text):
    """A crash record's ``key: value`` lines (crash-NN.txt) as a dict, the text itself under ``'text'``."""
    out = {'text': text}
    for line in text.splitlines()[1:40]:
        m = re.match(r'([a-z ]+): (.*)$', line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2).strip()
        elif not line.strip():
            break
    return out


def parse_crash_log(text):
    """The crashes of another maker's pad_crash.log (jjp_health.c, padvm_health.h) as :func:`parse_crash` gives them."""
    out = []
    for block in re.split(r'^(?=\[(?:crash|start)\] )', text, flags=re.M):
        m = re.match(r'\[crash\] (\S+ \S+) .*?pid \d+: (.*?), up (\d+) s', block)
        if not m:
            continue
        lines = [line.strip() for line in block.splitlines()[1:] if line.strip()]
        why = lines[0] if lines and not lines[0].startswith(('last switch', 'afterwards')) else ''
        sent = why.startswith('sent by another program')
        on_purpose = why.startswith('the game stopped itself')
        if OUR_FILES.search(why):
            whose = "PAD's mode library"
        elif sent or on_purpose or 'error in the game' in m.group(2) or re.search(r'\([^?)]', why):
            whose = "the game's own code"
        else:
            whose = ''                                 # the log could not name the code
        out.append({'number': 'log %d' % (len(out) + 1), 'when': m.group(1), 'whose': whose, 'text': block,
                    'summary': '%s, %s after the game program started%s' % (
                        m.group(2), _long(int(m.group(3))), ': ' + why if why else '')})
    return out


def _long(seconds):
    return _plural(seconds, 'second') if seconds < 120 else _plural(seconds // 60, 'minute')


def evidence_from_files(files, source='', names=None, shift=0):
    """:class:`Evidence` from ``{path under the card's root: bytes}`` (a logs zip's, or a rig's /dump)."""
    ev = Evidence(source=source, names=names or {}, shift=shift)
    crash_log = ''
    for path in sorted(files):
        base = path.rsplit('/', 1)[-1]
        data = files[path]
        if '/pad_history/' in '/' + path and fr.HISTORY_NAME.match(base):
            g = _game_of(base, data)
            if g is not None:
                ev.games.append(g)
        elif re.match(r'(.*/)?pad_crashes/crash-\d+\.txt$', path):
            ev.crashes.append(parse_crash(data.decode('utf-8', 'replace')))
        elif re.match(r'(.*/)?pad_crashes/hangs\.log(\.1)?$', path):
            ev.hangs += data.decode('utf-8', 'replace')
        elif re.match(r'(.*/)?dump/pad_health(\.1)?$', path):
            ev.health = (data.decode('utf-8', 'replace').splitlines() + ev.health if path.endswith('.1')
                         else ev.health + data.decode('utf-8', 'replace').splitlines())
        elif base in ('pad_crash.log', 'pad_crash.log.1'):       # another maker's; .1 is the older part
            said = data.decode('utf-8', 'replace')
            crash_log = said + '\n' + crash_log if base.endswith('.1') else crash_log + said
            ev.crash_log = True
        elif path in ('report.txt', 'status.txt'):
            ev.report += data.decode('utf-8', 'replace')
    ev.games.sort(key=lambda g: (g.start, g.name))
    ev.crashes.sort(key=lambda c: int(c.get('number', '0')) if c.get('number', '').isdigit() else 0)
    ev.crashes += parse_crash_log(crash_log)
    ev.maker = next((m for m in (trace_record.maker_of(g.sessions[0]) for g in reversed(ev.games)) if m),
                    'other' if ev.crash_log else '')
    return ev


ZIP_CAP = 512 << 20


def evidence_from_zip(path, names_for=None):
    """:class:`Evidence` from a Grab logs zip. *names_for*: ``title -> names`` (the switch and coil names)."""
    files = {}
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > ZIP_CAP:
                raise CheckError('That zip is too big to be the logs PAD collects.')
            for n in z.namelist():
                if re.search(r'(pad_history/|pad_crashes/|dump/pad_health|pad_crash\.log(\.1)?$|^report\.txt$)', n):
                    files[n] = z.read(n)
    except (OSError, zipfile.BadZipFile):
        raise CheckError('That is not a logs zip (Save the logs in Machine care makes one).') from None
    return _with_names(evidence_from_files(files, source=os.path.basename(path)), names_for)


def evidence_from_history(mid, names_for=None, status_text=''):
    """:class:`Evidence` from what this computer collected of a machine (core/machine_history.py)."""
    from . import machine_history as mh
    files = {}
    folder = mh.folder(mid)
    try:
        listing = os.listdir(folder)
    except OSError:
        listing = []
    for n in listing:
        if mh.NAME.match(n):
            with open(os.path.join(folder, n), 'rb') as f:
                files['dump/pad_history/' + n] = f.read()
    if status_text:
        files['status.txt'] = status_text.encode('utf-8')
    st = mh.state(mid)
    ev = evidence_from_files(files, source='the games this computer collected', shift=st.get('clock_shift') or 0)
    return _with_names(ev, names_for)


def _with_names(ev, names_for):
    if ev.maker:                                # its games bring their switches' names themselves
        names = {}
        for g in ev.games:
            names.update(trace_record.names_of(g.sessions[0]))
        ev.names = {'switch': names} if names else {}
        return ev
    title = next((g.title for g in reversed(ev.games) if g.title), '')
    if names_for and title:
        try:
            ev.names = names_for(title) or {}
        except Exception:                       # noqa: BLE001 - checks still run by board and bit
            ev.names = {}
    return ev


#: what a check reads under a card's (or a rig's) /dump
DUMP_PARTS = ('pad_history', 'pad_crashes', 'pad_health', 'pad_health.1')


def evidence_from_dir(root, source='', names_for=None, emulated=False):
    """:class:`Evidence` from a folder holding a card's ``dump/`` (an emulator rig's root, or an unpacked logs zip)."""
    files = {}
    dump = os.path.join(root, 'dump')
    for part in DUMP_PARTS:
        p = os.path.join(dump, part)
        if os.path.isdir(p):
            for n in os.listdir(p):
                if fr.HISTORY_NAME.match(n) or re.match(r'(crash-\d+\.txt|hangs\.log(\.1)?)$', n):
                    with open(os.path.join(p, n), 'rb') as f:
                        files['dump/%s/%s' % (part, n)] = f.read()
        elif os.path.isfile(p):
            with open(p, 'rb') as f:
                files['dump/' + part] = f.read()
    rp = os.path.join(root, 'report.txt')
    if os.path.isfile(rp):
        with open(rp, 'rb') as f:
            files['report.txt'] = f.read()
    ev = _with_names(evidence_from_files(files, source=source), names_for)
    ev.emulated = emulated
    return ev


#: the crash records, hangs and health numbers in one tar (the history comes by core/machine_history.py's collect)
FETCH = ('cd /dump 2>/dev/null && tar -cf - $(ls -d pad_crashes/crash-*.txt pad_crashes/hangs.log '
         'pad_crashes/hangs.log.1 pad_health pad_health.1 2>/dev/null) 2>/dev/null')


def evidence_from_machine(machine, mid, names_for=None, cap_mb=None, progress=None):
    """:class:`Evidence` from a machine over remote access: its new games collected to this computer first, then its
    crash records, hangs, health numbers and report read."""
    import tarfile
    from . import machine_care, machine_history as mh, machine_screen
    note = ''
    try:
        mh.collect(machine, mid=mid, cap_mb=cap_mb or mh.CAP_DEFAULT_MB, progress=progress)
    except Exception as e:                       # noqa: BLE001 - what the PC holds is still checked
        note = "Couldn't collect the newest games (%s), so the check uses what this computer holds." % e
    files = {}
    folder = mh.folder(mid)
    for n in (os.listdir(folder) if os.path.isdir(folder) else []):
        if mh.NAME.match(n):
            with open(os.path.join(folder, n), 'rb') as f:
                files['dump/pad_history/' + n] = f.read()
    try:
        kind = machine_care.kind(machine)
    except Exception:                            # noqa: BLE001 - the games this computer holds say whose they are
        kind = ''
    stern = kind in ('', 'stern')                # parity: dispatch, each maker's own crash log and status
    if not stern:
        for path in trace_history.crash_files(machine, kind):
            files[path.lstrip('/')] = machine_screen._bytes_of(
                machine, 'cat %s 2>/dev/null' % machine_care._quote(path), 60) or b''
    raw = machine_screen._bytes_of(machine, FETCH, 120) if stern else b''
    if raw:
        try:
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                for m in t.getmembers():
                    if m.isfile() and m.size < 64 << 20:
                        files['dump/' + m.name] = t.extractfile(m).read()
        except tarfile.TarError:
            pass
    try:
        report = machine_care.REPORT if stern else machine_care.PROFILES[kind]['status']
        files['report.txt'] = machine_care._sh(machine, report, 90).encode('utf-8')
    except Exception:                            # noqa: BLE001 - card space and Wi-Fi are then left out
        pass
    ev = evidence_from_files(files, source='the machine', shift=mh.state(mid).get('clock_shift') or 0)
    ev.note = note
    if not stern:
        ev.maker = kind
    return _with_names(ev, names_for)


class CheckError(Exception):
    pass


# ---- helpers -----------------------------------------------------------------------------------------------------

def _when(ev, g):
    """A game's label, with which of PAD's mods it ran (the ticket: mark each game by the mods that were on)."""
    if g.label:
        said = g.label
    elif g.start > 1000000000:
        said = 'the game of ' + time.strftime('%Y-%m-%d %H:%M', time.localtime(g.start + ev.shift))
    else:
        said = 'game ' + g.name
    if not g.runtime:
        return said + " (PAD's modes off)"
    if g.modes:
        names = sorted(g.modes)
        return said + ' (with %s%s)' % (', '.join(names[:3]), ' and %d more' % (len(names) - 3) if len(names) > 3 else '')
    return said


def _sw_name(ev, key):
    if ev.maker:                                 # its switches have a number and no board
        return ev.names.get('switch', {}).get(key) or trace_record.label_of(*key)
    name = fr._switch_name(ev.names, key[0], key[1])
    return name or 'the switch on %s, bit %d' % (fr.board(key[0]), key[1])


def _coil_name(ev, key):
    return ev.names.get('coil', {}).get(key) or 'coil %d on %s' % (key[1], fr.board(key[0]))


def _line(ev, e):
    """One record in words. Game marks are said plainly here (the recorder's own lines carry raw numbers)."""
    if ev.maker and e.kind == fr.SWITCH:
        return '%.3fs %s %s' % (e.ms / 1000, _sw_name(ev, (e.node, e.id)), 'closed' if e.a & 1 else 'opened')
    if e.kind != fr.MARK:
        return fr.describe(e, ev.names).strip()
    said = fr.MARKS.get(e.node, 'mark %d' % e.node)
    if e.node == 12:
        said = 'crash (signal %d, in %s)' % (e.id, CRASH_WHOSE.get(e.b, 'code it could not name'))
    elif e.node == 13:
        said = 'the game stuck for %d s' % e.a
    elif e.node in (8, 9, 10) and e.text:
        said = '%s: %s' % (said, e.text)
    elif e.node == fr.MARK_PLAYER:
        said = fr.player_said(e)
    elif e.node == fr.MARK_MODE_RESULT:
        said = fr.result_said(e)
    return '%.3fs %s' % (e.ms / 1000, said)


def _moment(ev, g, ms, match=None, before=2000, after=2000):
    """A moment of game *g* at *ms*: its label, how far into the game, and the record's lines around it."""
    s = g.sessions[0]
    start_ms = 0
    for se in g.sessions:
        for e in se.events:
            if e.kind == fr.MARK and e.node == 1:
                start_ms = e.ms
                break
    lines = []
    for se in g.sessions:
        for e in se.events:
            if ms - before <= e.ms <= ms + after and e.kind not in (fr.OUT, fr.REPLY, fr.SWMAP, fr.SWID, fr.STATS,
                                                                     fr.SCORE, fr.CENSUS) \
                    and not (ev.maker and e.kind == fr.SWSTATE):
                if match is None or match(e):
                    lines.append(_line(ev, e))
    del s
    if len(lines) > MOMENT_LINES:
        lines = lines[:MOMENT_LINES - 1] + ['... and %d more' % (len(lines) - MOMENT_LINES + 1)]
    at = max(0, ms - start_ms) // 1000
    return {'game': g.name, 'label': _when(ev, g), 'at': '%d min %02d s' % divmod(at, 60), 'lines': lines}


def _game_moment(ev, g, said):
    return {'game': g.name, 'label': _when(ev, g), 'at': '', 'lines': [said] if said else []}


def _plural(n, one, many=None):
    return '%d %s' % (n, one if n == 1 else (many or one + 's'))


def _events(g, kind, node=None):
    for se in g.sessions:
        for e in se.events:
            if e.kind == kind and (node is None or e.node == node):
                yield e


def _polarities(g):
    out = {}
    for se in g.sessions:
        for (node, bit), (_sid, pol) in fr.switch_ids(se).items():
            out[(node, bit)] = pol
    return out


def switch_life(g):
    """Per switch (node, bit) in game *g*: ``{'edges', 'closed_start', 'closed_end', 'closed_ms'}`` -- whether it was
    closed when the game began and when it ended (None: never known), and how long it was closed in all."""
    pols = _polarities(g)
    level, out = {}, {}
    first_ms = None
    last_ms = 0
    for se in g.sessions:
        for e in se.events:
            last_ms = max(last_ms, e.ms)
            if first_ms is None:
                first_ms = e.ms
            if e.kind == fr.SWSTATE:
                bits = e.a | e.b << 32
                for bit in range(64):
                    key = (e.node, bit)
                    if key not in level:
                        level[key] = (bits >> bit & 1, e.ms)
            elif e.kind == fr.SWITCH:
                key = (e.node, e.id)
                d = out.setdefault(key, {'edges': 0, 'closed_start': None, 'closed_end': None, 'closed_ms': 0})
                pol = pols.get(key, 0)
                if key not in level:
                    # not seen before this edge: it was the other level
                    level[key] = (1 - (e.a & 1), first_ms or e.ms)
                    d['closed_start'] = fr.switch_closed(level[key][0], pol)
                was, since = level[key]
                if fr.switch_closed(was, pol):
                    d['closed_ms'] += e.ms - since
                level[key] = (e.a & 1, e.ms)
                d['edges'] += 1
    for key, (lvl, since) in level.items():
        pol = pols.get(key, 0)
        d = out.setdefault(key, {'edges': 0, 'closed_start': None, 'closed_end': None, 'closed_ms': 0})
        if d['closed_start'] is None:
            d['closed_start'] = fr.switch_closed(lvl, pol) if not d['edges'] else d['closed_start']
        d['closed_end'] = fr.switch_closed(lvl, pol)
        if d['closed_end']:
            d['closed_ms'] += last_ms - since
    return out


# ---- the rules ---------------------------------------------------------------------------------------------------

def _crash_texts_by_number(ev):
    return {c.get('number'): c for c in ev.crashes if c.get('number')}


def rule_crashes(ev):
    """Crashes, put on whose code they were in: PAD's (its mode library, an add-on, a hook) or the game's."""
    out = []
    texts = _crash_texts_by_number(ev)
    groups = collections.OrderedDict()            # (whose, mode) -> [(game, ms, words)]
    seen_numbers = set()
    for g in ev.games:
        for e in _events(g, fr.MARK, MARK_CRASH):
            num = str(e.a)
            seen_numbers.add(num)
            text = texts.get(num, {})
            whose = e.b
            words = text.get('summary', '')
            if 'sent by another program' in words:
                whose = -1
            mode = ''
            m = re.search(r'while the mode (.+?) ran', words)
            if m:
                mode = m.group(1)
            else:
                mode = _mode_at(g, e.ms)
            groups.setdefault((whose, mode), []).append((g, e.ms, words))
    # crash records with no game in the history (it was not collected, or recording was off)
    for num, c in texts.items():
        if num in seen_numbers:
            continue
        words = c.get('summary', '')
        whose_t = c.get('whose', '')
        if 'sent by another program' in words:
            whose = -1
        elif "PAD's mode library" in whose_t or 'PAD add-on' in whose_t or 'trampoline' in whose_t:
            whose = 1 if "mode library" in whose_t else 2
        elif 'system library' in whose_t:
            whose = 4
        elif ev.maker and not whose_t:
            whose = -2                           # its crash log could not name the code
        else:
            whose = 3
        m = re.search(r'while the mode (.+?) ran', words)
        groups.setdefault((whose, m.group(1) if m else ''), []).append((None, 0, '%s: %s' % (
            c.get('when', 'crash %s' % num), words)))
    for (whose, mode), hits in groups.items():
        n = len(hits)
        moments = []
        for g, ms, words in hits[:MOMENTS]:
            if g is None:
                moments.append({'game': '', 'label': 'a crash record', 'at': '', 'lines': [words]})
            else:
                mo = _moment(ev, g, ms, before=3000, after=200)
                if words:
                    mo['lines'] = [words] + mo['lines']
                moments.append(mo)
        with_mode = ' while the mode %s ran' % mode if mode else ''
        if whose == -1:
            out.append(Finding('crash-sent', MACHINE, NOTE, 'The game was stopped from outside',
                               'The game stopped %s on a signal another program sent: not a fault in its code.'
                               % _plural(n, 'time'),
                               'Most likely someone or something on the machine ended the game on purpose (an '
                               'update, a restart from an app). Nothing to fix unless nobody did.', moments))
        elif whose in CRASH_OURS:
            out.append(Finding('crash-ours', OURS, SERIOUS, "The game crashed in PAD's software%s" % (
                ' (%s)' % mode if mode else ''),
                'The game crashed %s in %s%s.' % (_plural(n, 'time'), CRASH_WHOSE.get(whose, "PAD's code"),
                                                  with_mode),
                "Most likely a fault in PAD's own software%s. Report it with these games. Until it is fixed, turning "
                "that mode off should stop it." % (', in the mode %s' % mode if mode else ''), moments))
        else:
            mod_games = [g for g, _ms, _w in hits if g is not None and g.runtime]
            means = 'Most likely a fault in the game\'s own code.'
            if mod_games:
                means += (" PAD's modes were on in %d of these games, and PAD changes the game's code, so it could "
                          "still be ours: play a game with PAD's modes off to tell." % len(mod_games))
            elif ev.maker:
                means += (" PAD's modes run inside the game, so it could still be ours. Report it if it keeps "
                          "happening.")
            where = CRASH_WHOSE.get(whose, "the game's own code")
            title = 'The game crashed in its own code'
            if whose == -2:
                title, where = 'The game crashed', 'code its crash log could not name'
            out.append(Finding('crash-game', GAME, SERIOUS if n > 1 else LOOK, title,
                               'The game crashed %s in %s%s.' % (_plural(n, 'time'), where, with_mode), means,
                               moments))
    return out


def _mode_at(g, ms):
    """The PAD mode running at *ms* in game *g* (its last start with no stop since), or ''."""
    running = []
    for e in _events(g, fr.MARK):
        if e.ms > ms:
            break
        if e.node == MARK_MODE_START and e.text:
            running.append(e.text)
        elif e.node == MARK_MODE_STOP and e.text and e.text in running:
            running.remove(e.text)
    return running[-1] if running else ''


def _hang_blocks(text):
    """hangs.log's blocks: ``[{'when': line, 'where': where it is stuck}]``."""
    out = []
    for block in re.split(r'\n(?=\S.*hang)', text or ''):
        where = re.search(r'where it is stuck: (.*)', block)
        if where:
            out.append({'where': where.group(1), 'text': block.strip().splitlines()[0] if block.strip() else ''})
    return out


def rule_hangs(ev):
    """Stalls of 5 s or more without a crash, on PAD's code when the stuck thread was in it."""
    hits = []
    for g in ev.games:
        for e in _events(g, fr.MARK, MARK_HANG):
            hits.append((g, e.ms, e.a, _mode_at(g, e.ms)))
    blocks = _hang_blocks(ev.hangs)
    ours_where = [b for b in blocks if "PAD's mode library" in b['where'] or 'PAD add-on' in b['where']]
    if not hits and not blocks:
        return []
    n = max(len(hits), len(blocks))
    moments = [_moment(ev, g, ms, before=3000, after=1000) for g, ms, _s, _m in hits[:MOMENTS]]
    modes = sorted({m for _g, _ms, _s, m in hits if m})
    longest = max([s for _g, _ms, s, _m in hits] or [0])
    seen = 'The game stopped for 5 s or more without crashing, %s%s.' % (
        _plural(n, 'time'), ', the longest %d s' % longest if longest else '')
    if ours_where:
        seen += " The stuck thread was in PAD's code %s." % _plural(len(ours_where), 'time')
        return [Finding('hang-ours', OURS, SERIOUS, "The game hung in PAD's software", seen,
                        "Most likely PAD's own software%s held the game up. Report it with these games." % (
                            ' (the mode %s)' % ', '.join(modes) if modes else ''), moments)]
    means = "Most likely the game's own code held itself up, or the machine was very busy."
    if modes:
        means += (" PAD's mode %s was running at the time, so it could be ours: play a game with PAD's modes off to "
                  "tell." % ', '.join(modes))
    return [Finding('hang', GAME, LOOK, 'The game hung', seen, means, moments)]


def rule_refused(ev):
    """A PAD mode that never got to play: refused in most games, started in none."""
    refused, started = collections.Counter(), collections.Counter()
    where = {}
    for g in ev.games:
        r = {e.text for e in _events(g, fr.MARK, MARK_REFUSED) if e.text}
        for name in r:
            refused[name] += 1
            where.setdefault(name, []).append(g)
        for name in g.modes:
            started[name] += 1
    out = []
    for name, n in refused.items():
        if n >= REFUSED_GAMES and not started[name]:
            moments = [_moment(ev, g, next(e.ms for e in _events(g, fr.MARK, MARK_REFUSED) if e.text == name),
                               before=1000, after=500) for g in where[name][:MOMENTS]]
            out.append(Finding('refused', OURS, NOTE, 'The mode %s never got to play' % name,
                               'PAD held the mode %s back in %s, because another mode was running each time, and it '
                               'never started.' % (name, _plural(n, 'game')),
                               'Most likely its start shot comes while another mode always runs. Check when it is '
                               'set to start.', moments))
    return out


def _health_rows(ev):
    from . import machine_care
    samples, modes = [], collections.defaultdict(list)
    for line in ev.health:
        s, m = machine_care.parse_health([line])
        if s:
            samples.append(s)
        for x in m:
            modes[x.get('name') or 'a mode'].append(x)
    return samples, modes


def _num(d, k):
    v = d.get(k, '')
    return int(v) if v.lstrip('-').isdigit() else None


def _cap(t):
    return t[:1].upper() + t[1:]


def rule_mode_cost(ev):
    """A PAD mode over its tick budget, or keeping more and more memory, from the health numbers."""
    _samples, modes = _health_rows(ev)
    out = []
    for name, rows in modes.items():
        calls = sum(_num(r, 'calls') or 0 for r in rows)
        tops = [_num(r, 'max') or 0 for r in rows]
        top = max(tops or [0])
        spikes = sum(1 for t in tops if t >= SLOW_MAX_US)
        over = max([_num(r, 'over') or 0 for r in rows] or [0])
        # "mode" is the runtime's own name for the card's whole set of PAD modes
        many = name == 'mode'
        who = "PAD's modes" if many else 'the mode %s' % name
        if ev.emulated:
            slow = top >= EMU_SLOW_US
        else:
            slow = spikes >= SLOW_SPIKES or top >= SLOW_ONCE_US or over >= max(5, calls * SLOW_OVER_SHARE)
        if calls and slow:
            out.append(Finding('mode-slow', OURS, LOOK, '%s %s slow' % (_cap(who), 'are' if many else 'is'),
                               'The longest call took %.1f ms, and %s of %s took over 2 ms.' % (
                                   top / 1000.0, _plural(over, 'call'), '{:,}'.format(calls)),
                               'Most likely %s %s too much in one go, which can make the game stutter. '
                               'Report it.' % (who, 'do' if many else 'does'), []))
        heaps = [_num(r, 'heap') for r in rows if _num(r, 'heap') is not None]
        if len(heaps) >= 3 and heaps[-1] - heaps[0] >= HEAP_GROWS and heaps[-1] >= max(heaps) * 0.9:
            out.append(Finding('mode-memory', OURS, LOOK, '%s %s more and more memory' % (
                                   _cap(who), 'keep' if many else 'keeps'),
                               'Over %s %s kept %.1f MB more, and did not give it back.' % (
                                   _plural(len(heaps), 'sample'), 'they' if many else 'it',
                                   (heaps[-1] - heaps[0]) / 1048576.0),
                               'Most likely %s %s memory. A long session could run the machine out. '
                               'Report it.' % (who, 'leak' if many else 'leaks'), []))
    return out


def _temps(samples):
    return [_num(s, 'temp') for s in samples if _num(s, 'temp') is not None]


def _card_space(ev, samples):
    """``[(mount, free KB, size KB)]``: the last health sample's disk=, else the report's df lines."""
    full = []
    last_disk = next((s.get('disk', '') for s in reversed(samples) if s.get('disk', '-') not in ('', '-')), '')
    for part in last_disk.split(','):
        m = re.match(r'(\S+):(\d+)/(\d+)$', part)
        if m:
            full.append((m.group(1), int(m.group(2)), int(m.group(3))))
    if not full:
        for line in ev.report.splitlines():
            b = line.split()
            if len(b) == 4 and b[0] == 'disk' and b[2].isdigit() and b[3].isdigit():
                full.append((b[1], int(b[2]), int(b[3])))
            elif len(b) >= 6 and b[0].startswith('/dev/') and b[3].isdigit() and b[1].isdigit():
                full.append((b[5], int(b[3]), int(b[1])))
        full = list(dict.fromkeys(full))
        if ev.maker in OWN_DRIVE and any(m != '/' for m, _free, _size in full):
            full = [f for f in full if f[0] != '/']
    return full


def _nearly_full(ev, free, size):
    if ev.maker and size <= SMALL_DRIVE_KB:
        return size and free < size * FULL_SHARE
    return size and (free < size * FULL_SHARE or free < FULL_KB)


def _wifi_pct(ev):
    """The Wi-Fi signal in percent, as another maker's machine gives it (nmcli), or None."""
    m = re.search(r'^(?:nm )?yes:.*:\d+(?: MHz)?:(\d+)(?::[^:]*)?$', ev.report, re.M) if ev.maker else None
    return int(m.group(1)) if m else None


def _rssi(ev, samples):
    """The Wi-Fi signal in dBm: the middle health sample's, else the report's, else None."""
    wifi = [_num(s, 'wifi') for s in samples if _num(s, 'wifi') is not None]
    if wifi:
        return sorted(wifi)[len(wifi) // 2]
    m = re.search(r'^(?:wifi )?RSSI=(-?\d+)', ev.report, re.M)
    return int(m.group(1)) if m else None


def rule_machine_numbers(ev):
    """Heat, card space and Wi-Fi from the health numbers and the report."""
    samples, _ = _health_rows(ev)
    out = []
    temps = _temps(samples)
    if temps and max(temps) >= HOT_MC:
        hot = sum(1 for t in temps if t >= HOT_MC)
        out.append(Finding('heat', MACHINE, SERIOUS if max(temps) >= VERY_HOT_MC else LOOK,
                           'The processor runs hot',
                           'The processor reached %d °C (%s of %s at %d °C or more).' % (
                               round(max(temps) / 1000.0), _plural(hot, 'sample'), len(temps), HOT_MC // 1000),
                           'Most likely poor air flow in the backbox, a fan or a heat sink. It can make the game '
                           'slow down or crash.', []))
    full = _card_space(ev, samples)
    paused = [g for g in ev.games for se in g.sessions if se.stats.get(fr.STAT_HISTORY, (0, 0))[1] == 2]
    for mount, free, size in full:
        if _nearly_full(ev, free, size):
            out.append(Finding('card-full', MACHINE, SERIOUS, 'The %s is nearly full' % ('drive' if ev.maker else 'card'),
                               '%s has %d MB free of %d MB.' % (mount, free // 1024, size // 1024),
                               'The game may fail to save settings and scores. ' + (
                                   'Remove what is not needed, such as old update files.' if ev.maker else
                                   'Free some space: wipe the game history, or remove what is not needed.'), []))
    if paused and not any(f.rule == 'card-full' for f in out):
        out.append(Finding('card-full', MACHINE, LOOK, 'The card is nearly full',
                           'The machine paused its game history because the card was nearly full, in %s.' %
                           _plural(len(paused), 'game'),
                           'Free some space on the card: wipe the game history in Machine care.',
                           [_game_moment(ev, g, 'game history paused: the card is nearly full') for g in
                            paused[:MOMENTS]]))
    rssi = _rssi(ev, samples)
    drops = max([_num(s, 'drops') or 0 for s in samples] or [0])
    pct = _wifi_pct(ev)
    if (rssi is not None and rssi <= WEAK_DBM) or drops >= WIFI_DROPS or (pct is not None and pct <= WEAK_PCT):
        bits = []
        if rssi is None and pct is not None:
            bits.append('The Wi-Fi signal is %d%% (weak).' % pct)
        if rssi is not None:
            bits.append('The Wi-Fi signal is %d dBm' % rssi + (' (weak).' if rssi <= WEAK_DBM else '.'))
        if drops:
            bits.append('The connection dropped %s since the game started.' % _plural(drops, 'time'))
        out.append(Finding('wifi', MACHINE, NOTE, 'Weak Wi-Fi', ' '.join(bits),
                           'Most likely the router is too far from the machine. Scores and remote access can fail. '
                           'The game itself plays on.', []))
    return out


def rule_board_faults(ev):
    """A node board that stops answering or answers wrong."""
    per = collections.defaultdict(lambda: {'n': 0, 'games': [], 'kinds': collections.Counter(), 'first': {}})
    for g in ev.games:
        for se in g.sessions:
            for e in se.events:
                if e.kind == fr.FAULT and e.a in (1, 2, 3, 4, 7):
                    n, kind = 1, e.a
                elif e.kind == fr.FAULTS and e.id in (1, 2, 3, 4, 7):
                    n, kind = e.a, e.id
                else:
                    continue
                d = per[e.node]
                d['n'] += n
                d['kinds'][kind] += n
                if g not in d['games']:
                    d['games'].append(g)
                    d['first'][g.name] = e.ms
    out = []
    for node, d in sorted(per.items()):
        kinds = ', '.join('%s %s' % (_plural(c, 'time'), fr.FAULT_WHAT[k]) for k, c in d['kinds'].most_common())
        moments = [_moment(ev, g, d['first'][g.name], match=lambda e, node=node: e.node == node and e.kind in (
            fr.FAULT, fr.FAULTS), before=500, after=5000) for g in d['games'][:MOMENTS]]
        dropped = d['kinds'][1] + d['kinds'][2]
        level = SERIOUS if dropped >= 10 or len(d['games']) >= 2 else LOOK
        out.append(Finding('board', MACHINE, level, '%s has trouble talking to the game' % fr.board(node).capitalize(),
                           '%s, in %s: %s.' % (fr.board(node).capitalize(), _plural(len(d['games']), 'game'), kinds),
                           'Most likely a loose or damaged cable to that board, the board itself, or its power. '
                           'The bus does not tell the voltage, so a low supply looks the same. Check the cables and '
                           'connectors on that board first.', moments))
    return out


def _playing(ev):
    """The games long enough to judge switches by, oldest first."""
    return [g for g in ev.games if g.played and g.seconds >= QUIET_MIN_S]


def rule_switches(ev):
    """Switches that were part of play and stopped: silent for the newest games, or held closed through them."""
    games = _playing(ev)
    lives = [switch_life(g) for g in games]
    out = []
    keys = set()
    for life in lives:
        keys.update(life)
    for key in sorted(keys):
        # how many of the newest games in a row it was silent in, and held closed through
        quiet = stuck = 0
        for life in reversed(lives):
            d = life.get(key)
            if d and d['edges']:
                break
            quiet += 1
        for life in reversed(lives):
            d = life.get(key)
            if d and not d['edges'] and d['closed_end']:
                stuck += 1
            else:
                break
        before = lives[:len(lives) - quiet]
        if len(before) < QUIET_BEFORE_GAMES:
            continue
        hit = [life.get(key, {}).get('edges', 0) for life in before]
        active = sum(1 for h in hit if h)
        if active < len(before) * QUIET_BEFORE_SHARE or sum(hit) / len(before) < QUIET_BEFORE_EDGES:
            continue
        # it must have been in play in the newest games before the quiet ones too
        if not all(hit[-QUIET_BEFORE_GAMES:]):
            continue
        name = _sw_name(ev, key)
        quiet_games = games[len(games) - quiet:]
        if stuck >= STUCK_GAMES:
            moments = [_game_moment(ev, g, '%s closed the whole game, never opened' % name)
                       for g in quiet_games[-MOMENTS:]]
            out.append(Finding('switch-stuck', MACHINE, SERIOUS, '%s seems stuck closed' % name,
                               '%s stayed closed through the last %s, with no change at all. Before that it changed '
                               'in %d of %d games, about %d times a game.' % (
                                   name, _plural(stuck, 'game'), active, len(before), sum(hit) // len(before)),
                               'Most likely the switch is stuck closed: a bent blade or actuator, a ball stuck on it, '
                               'or a short in its wiring. The game may stop scoring it, or think a ball is there.',
                               moments))
        elif quiet >= QUIET_GAMES:
            moments = [_game_moment(ev, g, '%s: no change the whole game' % name) for g in quiet_games[-MOMENTS:]]
            out.append(Finding('switch-dead', MACHINE, SERIOUS, '%s stopped working' % name,
                               '%s did not change once in the last %s. Before that it changed in %d of %d games, '
                               'about %d times a game.' % (name, _plural(quiet, 'game'), active, len(before),
                                                          sum(hit) // len(before)),
                               'Most likely the switch is broken, out of adjustment, or a wire to it came off. It '
                               'could also be something on the playfield keeping the ball away from it.', moments))
    return out


def rule_chatter(ev):
    """A switch that flickers: bursts of very fast changes, many times in a game."""
    out = []
    if ev.maker and ev.maker not in FINE_MAKERS:
        return out
    per = collections.defaultdict(list)              # key -> [(game, ms of the first burst, bursts)]
    for g in ev.games:
        last = {}
        run = collections.Counter()
        bursts = collections.Counter()
        first = {}
        for e in _events(g, fr.SWITCH):
            key = (e.node, e.id)
            if key in last and e.ms - last[key] <= CHATTER_GAP_MS:
                run[key] += 1
                if run[key] == CHATTER_EDGES - 1:
                    bursts[key] += 1
                    first.setdefault(key, e.ms)
            else:
                run[key] = 0
            last[key] = e.ms
        for key, n in bursts.items():
            if n >= CHATTER_BURSTS:
                per[key].append((g, first[key], n))
    for key, hits in sorted(per.items()):
        name = _sw_name(ev, key)
        if re.search(r'spinner', name, re.I):
            continue
        # PAD-2568: Jersey Jack's recording shows the bare contacts, and a good flipper button's bounce for a few ms
        # each press (11 of 34 games of a healthy Godfather); Stern's boards take the bounce out.  A switch with no name
        # may be one of those buttons
        if ev.maker and (key not in ev.names.get('switch', {}) or re.search(r'flipper', name, re.I)):
            continue
        total = sum(n for _g, _ms, n in hits)
        moments = [_moment(ev, g, ms, match=lambda e, key=key: e.kind == fr.SWITCH and (e.node, e.id) == key,
                           before=50, after=200) for g, ms, _n in hits[:MOMENTS]]
        out.append(Finding('switch-chatter', MACHINE, LOOK, '%s flickers' % name,
                           '%s opened and closed several times within a few ms, %s, in %s.' % (
                               name, _plural(total, 'time'), _plural(len(hits), 'game')),
                           'Most likely a dirty or loose switch, or a loose wire or connector: one hit counts as '
                           'several, or the game misreads it.', moments))
    return out


# ---- ejects: which switch follows which coil -------------------------------------------------------------------

#: per-title facts the names do not give: title prefix -> [(coil name, switch names that show the ball arrived)]
FOLLOW_TABLE: dict = {}


def eject_pairs(names, title=''):
    """``[(coil key, coil name, {switch keys}, what)]``: coils that put a ball somewhere a switch sees it. Read from the
    names: the ball trough's coil is followed by the shooter lane switch. Its name starts with "trough": just
    "TROUGH" on every Spike 2 title, or "Trough Eject" and the like; not another trough's ("GROOT-TROUGH EJECT")."""
    coils = names.get('coil', {})
    sws = names.get('switch', {})
    pairs = []
    shooter = {k for k, n in sws.items() if re.search(r'shooter', n, re.I)}
    for key, n in coils.items():
        if shooter and re.match(r'\s*(ball\s+)?trough\b(\s*$|.*(eject|release|kick|feed))', n, re.I):
            pairs.append((key, n, shooter, 'the shooter lane'))
    for prefix, rows in FOLLOW_TABLE.items():
        if title.startswith(prefix):
            for coil, follow in rows:
                ck = next((k for k, n in coils.items() if n == coil), None)
                fk = {k for k, n in sws.items() if n in follow}
                if ck and fk:
                    pairs.append((ck, coil, fk, ' or '.join(sorted(follow))))
    return pairs


def rule_ejects(ev):
    """A coil fired to send a ball somewhere, and no ball got there (a trough eject with no ball in the shooter lane)."""
    title = next((g.title for g in reversed(ev.games) if g.title), '')
    pairs = eject_pairs(ev.names, title)
    if not pairs:
        return []
    out = []
    for ck, cname, follow, where in pairs:
        missed = []                       # (game, ms)
        fires = 0
        for g in ev.games:
            # only in a game the runtime marked: at power-on and in attract the game pulses the trough with no
            # ball to send (the rig sweep), and a stock game marks nothing to tell its play from attract
            if not g.played or not g.runtime:
                continue
            evs = [e for se in g.sessions for e in se.events]
            pols = _polarities(g)
            life = switch_life(g)
            held = any(d.get('closed_end') and not d['edges'] for k, d in life.items() if k in follow)
            if held:
                continue                  # a ball sits on the switch all game: the stuck-switch rule says so
            # the fires judged: in play, with the shooter lane empty (a ball already there can't arrive again;
            # Beatles pulses the trough every 6 s while the ball sits in the lane)
            closed = {k: bool(life.get(k, {}).get('closed_start')) for k in follow}
            playing = False
            fire_ms, closes = [], []
            for e in evs:
                if e.kind == fr.MARK and e.node == fr.MARK_GAME_START:
                    playing = True
                elif e.kind == fr.MARK and e.node == fr.MARK_GAME_OVER:
                    playing = False
                elif e.kind == fr.SWITCH and (e.node, e.id) in follow:
                    closed[(e.node, e.id)] = c = fr.switch_closed(e.a & 1, pols.get((e.node, e.id), 0))
                    if c:
                        closes.append(e.ms)
                elif (e.kind == fr.COIL and (e.node, e.id) == ck and e.a & 0xff in (1, 2) and playing
                      and not any(closed.values())):
                    fire_ms.append(e.ms)
            for i, ms in enumerate(fire_ms):
                fires += 1
                nxt = fire_ms[i + 1] if i + 1 < len(fire_ms) else ms + EJECT_FOLLOW_MS
                if not any(ms <= c <= min(ms + EJECT_FOLLOW_MS, max(nxt, ms + 500)) for c in closes):
                    missed.append((g, ms))
        games_missed = collections.OrderedDict()
        for g, ms in missed:
            games_missed.setdefault(g.name, (g, ms, 0))
            gg, mm, n = games_missed[g.name]
            games_missed[g.name] = (gg, mm, n + 1)
        if len(missed) < EJECT_MISSES:
            continue
        moments = [_moment(ev, g, ms, match=lambda e, ck=ck, follow=follow: (
            e.kind == fr.COIL and (e.node, e.id) == ck) or (e.kind == fr.SWITCH and (e.node, e.id) in follow) or
            e.kind == fr.MARK, before=500, after=EJECT_FOLLOW_MS) for g, ms, _n in list(games_missed.values())[:MOMENTS]]
        out.append(Finding('eject', MACHINE, SERIOUS if len(missed) >= 4 else LOOK,
                           'The %s fires but no ball reaches %s' % (cname, where),
                           'The %s fired %s. %d of those times no ball reached %s within %d s, in %s.' % (
                               cname, _plural(fires, 'time'), len(missed), where, EJECT_FOLLOW_MS // 1000,
                               _plural(len(games_missed), 'game')),
                           'Most likely a weak or failing %s (its coil, its fuse or its driver), a ball stuck, or '
                           'the switch at %s not seeing the ball.' % (cname, where), moments))
    return out


def rule_only_with_mode(ev):
    """A fault that comes only in games where one of PAD's modes ran: most likely that mode."""
    def faulted(g):
        kinds = set()
        for e in (e for se in g.sessions for e in se.events):
            if e.kind == fr.MARK and e.node == MARK_CRASH:
                kinds.add('a crash')
            elif e.kind == fr.MARK and e.node == MARK_HANG:
                kinds.add('a hang')
            elif e.kind in (fr.FAULT, fr.FAULTS):
                kinds.add('board faults')
        return kinds
    games = [g for g in ev.games if g.played]
    marked = [(g, faulted(g)) for g in games]
    modes = sorted({m for g in games for m in g.modes})
    out = []
    for kind in ('a crash', 'a hang', 'board faults'):
        bad = [g for g, k in marked if kind in k]
        if len(bad) < WITH_MODE_GAMES:
            continue
        for mode in modes:
            with_m = [g for g in games if mode in g.modes]
            without = [g for g in games if mode not in g.modes]
            if (all(mode in g.modes for g in bad) and len(without) >= WITHOUT_MODE_GAMES
                    and not any(kind in k for g, k in marked if g in without)):
                out.append(Finding('only-with-mode', OURS, SERIOUS, '%s only with the mode %s' % (
                    kind[0].upper() + kind[1:], mode),
                    '%s came in %d of %s where the mode %s ran, and in none of %s without it.' % (
                        kind[0].upper() + kind[1:], len(bad), _plural(len(with_m), 'game'), mode,
                        _plural(len(without), 'game')),
                    'Most likely the mode %s causes it. Turn it off and play a few games to be sure, then report '
                    'it.' % mode, [_game_moment(ev, g, '%s while the mode %s ran' % (kind[0].upper() + kind[1:], mode)) for g in bad[:MOMENTS]]))
    return out


# ---- what each check had to look at: why it could not run in words, or '' (PAD-2560) ----------------------------

def _recorded(ev):
    return [g for g in ev.games if g.sessions]


def _no_games(ev):
    return '' if _recorded(ev) else 'no recorded games'


def _no_crash_news(ev):
    if ev.maker:
        return '' if ev.crash_log else "needs the machine's crash log"
    return '' if ev.crashes else _no_games(ev)


def _no_hang_news(ev):
    return '' if ev.hangs else _no_games(ev)


def _no_mode_to_compare(ev):
    games = [g for g in _recorded(ev) if g.played]
    ran = collections.Counter(m for g in games for m in g.modes)
    if not ran:
        return _no_games(ev) or "none of PAD's modes was started"
    if any(n >= WITH_MODE_GAMES and len(games) - n >= WITHOUT_MODE_GAMES for n in ran.values()):
        return ''
    return 'needs %d games with a mode and %d without' % (WITH_MODE_GAMES, WITHOUT_MODE_GAMES)


def _no_mode_numbers(ev):
    if not ev.health:
        return 'no health numbers'
    return '' if _health_rows(ev)[1] else "none of PAD's modes was started"


def _too_few_runtime_games(ev):
    n = len([g for g in _recorded(ev) if g.runtime])
    return '' if n >= REFUSED_GAMES else "needs %d games with PAD's modes on" % REFUSED_GAMES


def _too_few_switch_games(ev):
    need = QUIET_BEFORE_GAMES + min(QUIET_GAMES, STUCK_GAMES)
    return '' if len(_playing(ev)) >= need else 'needs %d games of a minute or more' % need


def _no_ejects(ev):
    title = next((g.title for g in reversed(ev.games) if g.title), '')
    if not eject_pairs(ev.names, title):
        return 'no names for this game yet' if not ev.names.get('switch') else 'no ball trough named in this game'
    return '' if any(g.played and g.runtime for g in _recorded(ev)) else "no games with PAD's modes on"


def _no_flicker(ev):
    if ev.maker and ev.maker not in FINE_MAKERS:
        return "this machine's recording is too coarse to show it"
    if ev.maker and ev.games and not ev.names.get('switch'):
        return "the recorded games don't name the switches"
    return _no_games(ev)


def _numbers_read(ev):
    """``(read, not read)``: which of heat, card space and Wi-Fi *ev* has a number for."""
    samples, _ = _health_rows(ev)
    have = (('heat', bool(_temps(samples))), ('drive space' if ev.maker else 'card space', bool(_card_space(ev, samples))),
            ('Wi-Fi', _rssi(ev, samples) is not None or _wifi_pct(ev) is not None))
    return [w for w, h in have if h], [w for w, h in have if not h]


def _no_numbers(ev):
    return '' if _numbers_read(ev)[0] else "needs the machine's own report" if ev.maker else 'no health numbers'


#: every check in the order it runs: its id, its name on the page, the rule, and why it can't run ('' when it can)
CHECKS = (
    ('crashes', 'Crashes', rule_crashes, _no_crash_news),
    ('hangs', 'Hangs', rule_hangs, _no_hang_news),
    ('with-mode', 'Faults that follow one mode', rule_only_with_mode, _no_mode_to_compare),
    ('mode-cost', "Speed and memory of PAD's modes", rule_mode_cost, _no_mode_numbers),
    ('refused', 'Modes that never start', rule_refused, _too_few_runtime_games),
    ('boards', 'Node boards', rule_board_faults, _no_games),
    ('switches', 'Dead or stuck switches', rule_switches, _too_few_switch_games),
    ('chatter', 'Flickering switches', rule_chatter, _no_flicker),
    ('ejects', 'Ball trough', rule_ejects, _no_ejects),
    ('numbers', 'Heat, card space and Wi-Fi', rule_machine_numbers, _no_numbers),
)
#: a finding's level in words, as on its card
LEVEL_WORDS = {SERIOUS: 'Needs fixing', LOOK: 'Worth a look', NOTE: 'A note'}


#: the names of the checks that say something else on another maker's machine
MAKER_LABELS = {'boards': 'Circuit boards', 'numbers': 'Heat, drive space and Wi-Fi'}


def offered(maker):
    """Whether *maker*'s machines can be checked: the ones whose games PAD records."""
    # parity: PAD's modes on a Chicago Gaming or Pedretti machine write nothing down about a game
    return maker == 'stern' or trace_history.has(maker)


def _checks(maker):
    """:data:`CHECKS` as they go on *maker*'s machine ('' for a Stern)."""
    if not maker:
        return CHECKS
    return [(cid, MAKER_LABELS.get(cid, label), rule, (lambda _ev, cid=cid: NOT_KEPT[cid]) if cid in NOT_KEPT else why)
            for cid, label, rule, why in CHECKS]


def waiting(maker=''):
    """The page's rows before a check has run any of them. *maker*: whose machine it is, '' for a Stern."""
    return [{'id': cid, 'label': label, 'state': 'wait', 'words': ''} for cid, label, _rule, _why in _checks(maker)]


def _row(ev, cid, label, found, why):
    """A finished check's row. One that had nothing to look at is never called OK."""
    if found:
        level = max(f.level for f in found)
        state, words = 'note' if level == NOTE else 'bad', LEVEL_WORDS[level]
    elif why(ev):
        state, words = 'skip', 'Not checked: %s' % why(ev)
    else:
        state, words = 'ok', 'OK'
        missing = _numbers_read(ev)[1] if cid == 'numbers' else []
        if missing:
            words = 'OK, but no reading for %s' % ' or '.join(missing)
    return {'id': cid, 'label': label, 'state': state, 'words': words}


def check(ev, each=None):
    """Every rule over *ev*: its findings, worst first (ours before the game's before the machine's at a level).
    *each* is called with a check's row as it finishes."""
    out = []
    for cid, label, rule, why in _checks(ev.maker):
        found = rule(ev)
        out.extend(found)
        if each:
            each(_row(ev, cid, label, found, why))
    # an only-with-mode finding says the same as the game crash/hang it explains, better
    explained = {f.title.split(' only with')[0].lower() for f in out if f.rule == 'only-with-mode'}
    if 'a crash' in explained:
        out = [f for f in out if f.rule != 'crash-game']
    if 'a hang' in explained:
        out = [f for f in out if f.rule != 'hang']
    order = {OURS: 0, GAME: 1, MACHINE: 2}
    return sorted(out, key=lambda f: (-f.level, order[f.whose]))


def games_line(ev):
    """One sentence on what was checked: how many games, and how many with PAD's modes on."""
    n = len([g for g in ev.games if g.sessions and g.played])
    with_mods = sum(1 for g in ev.games if g.sessions and g.played and g.runtime)
    if not n:
        return 'There are no recorded games to check.'
    said = 'Checked %s' % _plural(n, 'recorded game')
    if ev.maker:
        pass                                     # PAD's modes are what records there: every game has them
    elif with_mods == n:
        said += ", all with PAD's modes on"
    elif with_mods:
        said += ", %d with PAD's modes on and %d without" % (with_mods, n - with_mods)
    else:
        said += ", none with PAD's modes on"
    if ev.crashes:
        said += ', and %s' % _plural(len(ev.crashes), 'crash record')
    return said + '.'


def skipped(ev):
    """What could not be checked, in words (``[]`` when everything was)."""
    out = []
    if ev.maker:                                 # each check's row says it
        return out
    if ev.games and not ev.names.get('switch'):
        out.append("Switches and coils are named by board and bit, and the ball-eject check is skipped: this "
                   "computer has no switch names for this game yet. Start it once on the emulator to get them.")
    if not ev.health:
        out.append('Heat, memory and each mode\'s cost need the health numbers, which only a logs zip carries.')
    elif ev.emulated:
        out.append("Short slow calls of PAD's modes: an emulator runs slower than the machine, so only a call of "
                   "half a second or more is counted.")
    return out


def run(ev, each=None):
    """The whole answer for the page: ``{'line', 'verdict', 'findings', 'skipped', 'source', 'checks'}``. *each* is
    called with a check's row as it finishes; ``checks`` is all of them."""
    rows = []

    def done(row):
        rows.append(row)
        if each:
            each(row)
    found = check(ev, done)
    counts = collections.Counter(f.whose for f in found)
    if not found:
        verdict = 'Nothing wrong found.' if ev.games or ev.crashes or ev.health else ''
    else:
        verdict = ' '.join('%s: %s.' % (WHOSE_WORDS[w], _plural(counts[w], 'finding')) for w in (OURS, GAME, MACHINE)
                           if counts[w])
    return {'line': games_line(ev), 'verdict': verdict, 'findings': [f.as_dict() for f in found],
            'skipped': ([ev.note] if ev.note else []) + skipped(ev), 'source': ev.source, 'checks': rows}
