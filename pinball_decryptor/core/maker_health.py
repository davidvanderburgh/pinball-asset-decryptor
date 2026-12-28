"""PAD-2573: Machine health's live feed on the makers without a flight recorder (Jersey Jack, Pinball Brothers, Barrels of
Fun, Spooky, American, Dutch, Chicago Gaming).

What those machines have is what PAD's own runtime writes while the game plays, and :data:`SCRIPT` sends it on as it grows:

- **the input trace** (core/trace_history.py): every switch, the game and ball marks, and the custom modes' starts and
  ends, a line at a time, within about 2 seconds. Chicago Gaming's runtime keeps none;
- **the health log** ``pad_health.log``, rewritten every 60 s: how often each switch closed and each coil fired since the
  game program started, and the program's process;
- **the mode log** of the maker's runtime;
- **/proc**, as on a Stern: the processor, the memory, the temperature and the load.

The script reads and never writes: no file, no FIFO, nothing to clean up. It ends when this side goes (its next ``echo``
fails) or after the view's 30 minutes. :class:`MakerFeed` reads its lines for :class:`machine_health.HealthState` and
lays its own switches, coils, events and mode log over the page's snapshot.

The traces' clocks differ (since the machine started, or since the game program did), so each game is placed on this
computer's clock by its own "start at" line, which carries the machine's date."""
from __future__ import annotations

import collections
import datetime
import functools
import glob
import json
import os
import re

from . import flight_record as fr
from . import machine_replay as mr
from . import trace_history, trace_record

#: a game in the trace counts as being played when its file was written this recently
FRESH_S = 600
MAX_PENDING = 500
#: a switch's row stays lit this long after its change arrived (the lines come every 2 s)
LIT_S = 2.0

#: maker: the names of its runtime's mode log, the best first
LOGS = {'jjp': 'jjpmodes.log', 'pb': 'padvm.log', 'spooky': 'pad_modes.log padunity.log padmodes.log',
        'ap': 'padmodes.log', 'dp': 'padmodes.log', 'bof': 'pad_modes.log', 'cgc': 'rules.log vm.log'}
#: more folders these files can lie in than beside the trace and the modes
FOLDERS = {'spooky': '/game/logs /game/tmp', 'ap': '/game/logs', 'dp': '/home/dp/game/logs',
           'bof': '/home/pinball/extracted/decrypt/padselect/vm /home/pinball/extracted/decrypt/padselect/pad',
           'cgc': '/home/debian/emumm /home/debian/pin /opt/pin /home/ubuntu/pin /tmp/pad_vm'}

#: ``{place}`` sets T (the trace) and M (the modes' folders). Blocks run from ``@tr`` / ``@lg`` / ``@hl`` to ``@end``; a
#: file's new part is ``cat`` on a descriptor kept open, so a line still being written comes in two pieces.
SCRIPT = r'''trap '' PIPE
cd /
N='
'
n=0; T=; M=; H=; L=; TI=; LI=; hs=
dirs() {{
  [ -n "$T" ] && dirname "$T"
  IFS=$N; for m in $M; do d=$(dirname "$m"); echo "$m"; echo "$d"; echo "$d/vm"; done
  IFS=' '; for d in {folders}; do echo "$d"; done
}}
pick() {{
  for f in "$@"; do
    set --
    IFS=$N; for d in $D; do [ -r "$d/$f" ] && set -- "$@" "$d/$f"; done; unset IFS
    [ $# -gt 0 ] && {{ ls -t "$@" | head -n 1; return; }}
  done
}}
look() {{
  if [ $((n % 150)) = 1 ] || [ ! -r "$T" ]; then {place}; fi
  D=$(dirs); [ -r "$H" ] || H=$(pick pad_health.log); [ -r "$L" ] || L=$(pick {logs})
  echo "@now $(date '+%s %Y-%m-%d %H:%M:%S')"
  t=; [ -r "$T" ] && t=1; echo "@files trace=$t health=${{H:+1}} log=${{L:+1}}"
}}
inode() {{ set -- $(ls -ilnL "$1" 2>/dev/null); I=$1; S=$6; }}
follow() {{
  if [ -n "$4" ]; then
    echo "@$3"; eval "cat <&$1"; echo; echo @end
    [ $((n % 5)) = 0 ] && [ -r "$2" ] || return
    inode "$2"
    while read k v; do [ "$k" = pos: ] && p=$v; done < /proc/$$/fdinfo/$1
    [ "$I" = "$4" ] && [ "$S" -ge "$p" ] && return
    eval "exec $1< \"\$2\""; echo "@new $3"; return
  fi
  [ -r "$2" ] || return
  inode "$2"; eval "exec $1< \"\$2\""
  echo "@new $3 $(date -r "$2" +%s 2>/dev/null)"; echo "@$3"
  # through cat: it leaves $1 at the end of what it read, which not every tail does (Ubuntu 26.04's reads the file again)
  if [ $3 = tr ]; then
    l=$(grep -an '^\[trace\].* start at' "$2" | tail -n 1); l=${{l%%:*}}
    if [ -n "$l" ]; then eval "cat <&$1" | tail -n +$l; else eval "cat <&$1 >/dev/null"; fi
  else
    eval "cat <&$1" | tail -n 40
  fi
  echo; echo @end
}}
while [ $n -lt {count} ]; do
  n=$((n + 1))
  echo '@t m' || break
  # a log that is not there yet (no game since the modes went on) is looked for sooner
  k=30; [ -r "$T" ] && [ -r "$H" ] || k=4
  [ $((n % k)) = 1 ] && look
{proc}
  if [ -r "$H" ] && IFS= read -r h < "$H"; then
    p=${{h##* pid }}; p=${{p%%,*}}; a=; [ -d "/proc/$p" ] && a=1
    if [ "$h$a" != "$hs" ]; then hs=$h$a; echo @hl; [ -n "$a" ] && cat "$H"; echo; echo @end; fi
  fi
  I=; follow 5 "$L" lg "$LI"; [ -n "$I" ] && LI=$I
  I=; follow 4 "$T" tr "$TI"; [ -n "$I" ] && TI=$I
  echo @e || break
  sleep {every}
done
'''


def script(kind, count=None, every=None):
    """The shell that sends *kind*'s live feed."""
    from . import machine_health as mh
    # parity: Chicago Gaming's runtime writes no input trace; the switches' counts come from its health log
    place = trace_history.PLACES[kind] if trace_history.has(kind) else 'T=; M='
    return SCRIPT.format(place=place, folders=FOLDERS.get(kind, ''), logs=LOGS[kind], proc=mh.PROC_LINES.rstrip(),
                         count=count or mh.VIEW_SECONDS // mh.SAMPLE_SECONDS,
                         every=mh.SAMPLE_SECONDS if every is None else every)


# ---- names ------------------------------------------------------------------------------------------------------

#: the machine's own word for a title (maker_machines.GAME_SH) -> the port files'
_TITLES = {'dp': {'tbl': 'big_lebowski'},
           'bof': {'lab': 'labyrinth', 'wmh': 'winchester'},
           'cgc': {'mm_remake': 'MM', 'afm_remake': 'AFM', 'mb_remake': 'MB', 'pulp_fiction': 'PF',
                   'cactus_canyon': 'CC'}}


def port_key(kind, key):
    return trace_record.title_key(kind, _TITLES.get(kind, {}).get(key, key))


@functools.lru_cache(maxsize=32)
def _port(kind, key, version=''):
    """The title's port file ({} when none): the version's own, else the newest."""
    where = {'cgc': 'cgc_emu/modes/ports'}.get(kind) or trace_record.PORTS.get(kind)
    if not where or not key:
        return {}
    tools = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools'))
    found = sorted(glob.glob(os.path.join(tools, *where.split('/'), glob.escape(key) + ('*' if kind == 'cgc' else '-*')
                                          + '.json')))
    if kind == 'cgc':                          # parity: dispatch, its files are PF102, PF104, CC, CC117
        found = [p for p in found if re.fullmatch(re.escape(key) + r'\d*\.json', os.path.basename(p))]
    own = [p for p in found if version and os.path.basename(p) == '%s-%s.json' % (key, version)]
    for path in own or found[-1:]:
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            break
    return {}


def _names(port, what):
    said = port.get(what + '_names') or {}
    try:
        return {int(n): trace_record.plain_name(said.get(k) or k) for k, n in (port.get(what + '_ids') or {}).items()}
    except (TypeError, ValueError, AttributeError):
        return {}


# ---- the feed ---------------------------------------------------------------------------------------------------

_HEALTH = re.compile(r'^\[health\] (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*?) ?pid (\d+), up (\d+) s')
_HSW = re.compile(r'^\[sw\] (\d+) (?:(.*) )?on (\d+) off (\d+) last (-?\d+) ms')
_HCOIL = re.compile(r'^\[coil\] ([0-9A-Fa-f]+) (?:(.*) byte \d+ bit \w+ )?pulses (\d+) holds (\d+)'
                    r'(?: rule fires (\d+) \(switch -?\d+\))? last (-?\d+) ms')
_ISO = re.compile(r'^\[?(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:[.,]\d+)?\]? ?(.*)$')
_HMS = re.compile(r'^\[?(\d\d):(\d\d):(\d\d)(?:\.(\d+))?\]? ?(.*)$')


def _stamp(text):
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        return None


class _Clock:
    """A game's milliseconds on this computer's clock."""

    def __init__(self, off=None):
        self.off = off

    def at(self, ms):
        return None if self.off is None or ms is None else ms / 1000.0 + self.off

    def see(self, ms, arrived):
        """*ms* is what the newest line of a live batch says: it happened before it arrived, and not long before."""
        o = arrived - ms / 1000.0
        if self.off is None or o < self.off or o > self.off + 30:
            self.off = o


class MakerFeed:
    """What a maker's machine sends, read for the page. :meth:`line` takes the script's lines and says whether it was one
    of the feed's; :meth:`fill` puts what they say into a snapshot. HealthState's lock is held around both."""

    def __init__(self, kind, game=''):
        self.kind = kind
        self.title, self.version = port_key(kind, game or ''), ''
        self.files = {}
        self._block = None                 # (tag, lines) while inside one
        self._part = {'tr': '', 'lg': ''}   # a line that came in two pieces
        self._first = {}                   # tag -> the file's age on the machine when it was opened, until its first block
        self.machine = None                # (the machine's epoch, its local time, when it said so)
        self.up = None                     # (seconds since the machine started, when it said so)
        self.n = 0
        # the game in the trace
        self.game = None                   # its number, None between games
        self.stale = False                 # a game nobody finished: the machine was switched off in it
        self.clock = _Clock()
        self.start_ms = 0
        self.known = False                 # whether the switches' states are known
        self.closed = set()
        self.hits = collections.Counter()
        self.sw_last = {}                  # number -> (clock, ms)
        self.sw_seen = {}                  # number -> when its last change arrived
        self.pending = []                  # switch lines between games: the next game's first seconds
        self.trace_names = {}
        self.events = collections.deque(maxlen=600)
        self.log = collections.deque(maxlen=400)
        # the health log
        self.pid = ''
        self.alive = None
        self.prog_start = None
        self.h_sw, self.h_coil, self.h_names = {}, {}, {}
        self._name()

    # -- names
    def _name(self):
        port = _port(self.kind, self.title, self.version)
        self.sw_names = {k: v for k, v in _names(port, 'switch').items() if v}
        self.coil_names = {k: v for k, v in _names(port, 'coil').items() if v}
        #: Bon Jovi: the game's numbers are made up from its boards, the health log's are the boards' own
        self.own_numbers = bool(self.sw_names) and min(self.sw_names) >= 1000

    def switch_name(self, n):
        return self.trace_names.get(n) or self.sw_names.get(n) or self.h_names.get(n) or ''

    # -- lines
    def line(self, line, arrived):
        if self._block is not None:
            tag, lines = self._block
            if line == '@end':
                self._block = None
                self._take(tag, lines, arrived)
            else:
                lines.append(line)
            return True
        word, _, rest = line.partition(' ')
        if word in ('@tr', '@lg', '@hl'):
            self._block = (word[1:], [])
        elif word == '@new':
            tag, _, mtime = rest.partition(' ')
            self._part[tag] = ''
            if mtime.strip().isdigit():
                self._first[tag] = self.machine[0] - int(mtime) if self.machine else 0
        elif word == '@now':
            epoch, _, said = rest.partition(' ')
            when = _stamp(said.strip())
            if epoch.isdigit() and when:
                self.machine = (int(epoch), when, arrived)
        elif word == '@files':
            self.files = {k: bool(v) for k, _, v in (p.partition('=') for p in rest.split())}
        elif word == '@up':
            try:
                self.up = (float(rest), arrived)
            except ValueError:
                pass
            return False
        else:
            return False
        return True

    def _take(self, tag, lines, arrived):
        text = '\n'.join(lines).replace('\0', '')
        if tag == 'hl':
            self._health(text.split('\n'), arrived)
            return
        parts = (self._part[tag] + text).split('\n')
        self._part[tag] = parts.pop()
        age = self._first.pop(tag, None)
        if tag == 'tr':
            self._trace(parts, arrived, age)
        else:
            for x in parts:
                if x.strip():
                    self._log(x.rstrip('\r'), arrived, age is not None)

    # -- the input trace
    def _event(self, ms, kind, name, what, clock=None):
        self.n += 1
        self.events.append((clock or self.clock, ms, kind, name, what, self.n))

    def _mark(self, ms, mark, name='', what=''):
        self._event(ms, 'mark', name, what or fr.MARKS[mark])

    def _edge(self, ms, n, down, arrived):
        self._event(ms, 'switch', self.switch_name(n) or 'Switch %d' % n, 'closed' if down else 'opened')
        self.sw_last[n] = (self.clock, ms)
        self.sw_seen[n] = arrived
        if self.game is not None and ms >= self.start_ms:       # what came before the start is in its [swstate]
            (self.closed.add if down else self.closed.discard)(n)
            if down:
                self.hits[n] += 1

    def _start(self, m):
        ms, started = int(m.group(1)), int(m.group(3))
        self.game, self.start_ms, self.stale = int(m.group(2)), ms, False
        off = None
        if self.machine and started > 0:
            # the line's date is a whole second, cut: half a second more is the likelier moment
            off = started + 0.5 - ms / 1000.0 + self.machine[2] - self.machine[0]
            if self.up and abs(self.up[1] - self.up[0] - off) <= 2:
                off = self.up[1] - self.up[0]                    # counted since the machine started: exact
        self.clock = _Clock(off)
        self.known, self.closed = False, set()
        self.hits.clear()
        self.sw_last.clear()
        title = port_key(self.kind, m.group(4))
        if (title, m.group(5)) != (self.title, self.version):
            self.title, self.version, self.trace_names = title, m.group(5), {}
            self._name()

    def _trace(self, lines, arrived, age):
        newest = None
        before = self.n
        for line in lines:
            m = mr.EDGE.match(line)
            if m:
                newest = int(m.group(1))
                edges = [(newest, int(n), sign == '+') for sign, n in trace_record._ONE_EDGE.findall(line[m.end():])]
                if self.game is None:
                    self.pending = (self.pending + edges)[-MAX_PENDING:]
                else:
                    for e in edges:
                        self._edge(*e, arrived)
                continue
            m = mr.START.match(line)
            if m:
                newest = int(m.group(1))
                self._start(m)
                lead, self.pending = self.pending, []
                for e in lead:
                    if e[0] <= newest:
                        self._edge(*e, arrived)
                self._mark(newest, fr.MARK_GAME_START)
                continue
            m = trace_record._SWSTATE.match(line)
            if m:
                self.known = True
                self.closed = {int(x) for x in m.group(2).split(',') if x}
                continue
            m = mr.SWMAP_LINE.match(line)
            if m:
                got = mr.swmap_of(_Lines([line]))
                self.trace_names = {n: trace_record.plain_name(v[3]) or v[3] for n, v in got.items() if v[3]}
                continue
            m = mr.BALL.match(line)
            if m:
                newest = int(m.group(1))
                self._mark(newest, fr.MARK_BALL_END, '', 'ball %s end' % m.group(2))
                continue
            m = mr.OVER.match(line)
            if m:
                newest = int(m.group(1))
                self._mark(newest, fr.MARK_GAME_OVER)
                self.game, self.known, self.closed = None, False, set()
                continue
            m = mr.MODE_LINE.match(line)
            if m:
                newest = int(m.group(1))
                self._mode(newest, m.group(2))
        if age is not None:                                      # the file as it was when the page opened
            if age > FRESH_S or self.alive is False or (
                    self.prog_start is not None and arrived - age < self.prog_start - 2):
                self.stale = True
                self.events.clear()
                self.sw_last.clear()
            self.sw_seen.clear()
        elif newest is not None:
            self.stale = False
        if newest is not None and self.n != before and (age is None or self.clock.off is None):
            self.clock.see(newest, arrived)

    def _mode(self, ms, said, clock=None):
        for mark, pattern in ((8, trace_record._MODE_ON), (9, trace_record._MODE_OFF)):
            m = pattern.match(said)
            if m:
                self._event(ms, 'mark', m.group(1).strip('" ')[:60], fr.MARKS[mark], clock)
                return

    # -- the health log
    def _wall(self, when):
        """The machine's local time *when* on this computer's clock."""
        if when is None or not self.machine:
            return None
        return self.machine[2] + (when - self.machine[1]).total_seconds()

    def _dead(self, arrived):
        if self.alive:
            self._event(int(arrived * 1000), 'mark', '', 'the game program stopped', _Clock(0.0))
        self.alive = False
        self.stale = True

    def _health(self, lines, arrived):
        m = next((x for x in map(_HEALTH.match, lines) if x), None)
        if not m:
            self._dead(arrived)
            return
        written = self._wall(_stamp(m.group(1)))
        start = (arrived if written is None else min(written, arrived)) - int(m.group(4))
        if self.pid and m.group(3) != self.pid:
            self._dead(arrived)                                  # it started again between two looks
            self._event(int(start * 1000), 'mark', '', 'the game program started', _Clock(0.0))
        self.pid, self.alive, self.prog_start = m.group(3), True, start
        said = m.group(2).split()
        if self.kind == 'jjp' and said and not self.version:     # parity: dispatch, only JJP's log names the title
            self.title = said[0]
        self.h_sw, self.h_coil = {}, {}
        for line in lines:
            m = _HSW.match(line)
            if m:
                n = int(m.group(1))
                if m.group(2) and m.group(2) != '?':
                    self.h_names[n] = trace_record.plain_name(m.group(2)) or m.group(2)
                if not self.own_numbers:
                    self.h_sw[n] = (int(m.group(3)), start + int(m.group(5)) / 1000.0)
                continue
            m = _HCOIL.match(line)
            if m:
                n = int(m.group(1), 10 if m.group(2) else 16)    # JJP counts its coils, the others say the driver
                name = m.group(2) if m.group(2) and m.group(2) != '?' else ''
                self.h_coil[n] = (int(m.group(3)) + int(m.group(4)) + int(m.group(5) or 0),
                                  start + int(m.group(6)) / 1000.0,
                                  trace_record.plain_name(name) or name or self.coil_names.get(n) or 'Coil %d' % n)

    # -- the mode log
    def _log(self, line, arrived, old):
        t = None if old else arrived
        m = mr.JJP_LOGLINE.match(line)
        if m:
            line = m.group(3)
            if self.up:
                t = self.up[1] - self.up[0] + int(m.group(1)) + int(m.group(2)) / 1000.0
            if t is not None and (not old or arrived - t < FRESH_S):
                self._mode(int(t * 1000), line, _Clock(0.0))
        else:
            m = _ISO.match(line)
            if m:
                t, line = self._wall(_stamp(m.group(1) + ' ' + m.group(2))) or t, m.group(3)
            else:
                m = _HMS.match(line)
                if m and self.machine:
                    h, mi, s = (int(x) for x in m.groups()[:3])
                    if h < 24 and mi < 60 and s < 60:
                        when = self.machine[1].replace(hour=h, minute=mi, second=s)
                        t = self._wall(when)
                        if t > arrived + 60:                     # yesterday's
                            t -= 86400
                        t, line = t + float('0.' + (m.group(4) or '0')), m.group(5)
        self.n += 1
        self.log.append((t if t is None else min(t, arrived), line, self.n))

    # -- the page
    def playing(self):
        return self.game is not None and not self.stale

    def fill(self, out, now, events=300):
        """*out*, HealthState's snapshot, with what this machine sends laid over it."""
        def ago(t):
            return None if t is None else round(max(0.0, now - t), 1)

        on = self.playing()
        # Barrels of Fun's health log holds no switches: between games its last game's hits stay up
        last_game = not on and not self.stale and not self.h_sw and bool(self.hits)
        switches = []
        for n in sorted(set(self.trace_names) | set(self.sw_names) | set(self.h_sw) | set(self.sw_last)):
            count, last = self.h_sw.get(n, (0, None))
            if n in self.sw_last:
                clock, ms = self.sw_last[n]
                last = max(x for x in (last, clock.at(ms), 0.0) if x is not None) or None
            node, bit = trace_record.place(n)
            hits = self.hits.get(n, 0) if on or last_game else count
            name = self.switch_name(n)
            if not name and (hits or last is not None):
                name = 'Switch %d' % n
            switches.append({'node': node, 'bit': bit, 'name': name, 'hits': hits, 'ago': ago(last),
                             'closed': n in self.closed if on and self.known else None,
                             'fresh': now - self.sw_seen.get(n, 0) < LIT_S})
        out['switches'] = switches
        coils = [{'node': trace_record.FIRST_NODE, 'idx': n, 'name': self.coil_names.get(n, ''), 'fires': 0, 'ago': None,
                  'fresh': False} for n in self.coil_names if n not in self.h_coil]
        coils += [{'node': trace_record.FIRST_NODE, 'idx': n, 'name': name, 'fires': fires, 'ago': ago(last),
                   'fresh': False} for n, (fires, last, name) in self.h_coil.items()]
        out['coils'] = sorted(coils, key=lambda c: c['idx'])
        out['boards'] = []
        evs = []
        for clock, ms, kind, name, what, n in list(self.events)[-events:]:
            t = clock.at(ms)
            evs.append({'n': n, 't': None if t is None else round(t, 3), 'k': kind, 'name': name, 'what': what})
        out['events'] = evs
        out['log'] = [{'n': n, 't': None if t is None else round(t, 3), 'text': text} for t, text, n in self.log]
        since = self.clock.at(self.start_ms) if on else self.prog_start
        out.update(title=trace_record.title_name(self.title) or _port(self.kind, self.title).get('title') or self.title,
                   counts_since=ago(since), counts_game=on, counts_last=last_game, lost=0, maker=self.kind,
                   has={'trace': trace_history.has(self.kind), 'coils': bool(self.h_coil),
                        'boards': False, 'modes': False, 'pad': any(self.files.values()) if self.files else None,
                        'running': self.alive})
        return out


class _Lines:
    """What machine_replay.swmap_of reads of a game: its lines."""

    def __init__(self, lines):
        self.lines = lines
