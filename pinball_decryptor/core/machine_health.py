"""PAD-1791: the Machine health page's live feed - every switch, coil, board and mode mark as it happens, with the
machine's numbers beside them.

Two streams come from the machine, over remote access (or, on the emulator, from the rig's game in WSL):

- **The flight recorder's records.** ``pad-rec.so`` (PAD-1787) writes them to the FIFO ``/run/pad-rec.live`` while
  something reads it, and only then (its records are the 16-byte ones :mod:`flight_record` reads). The machine runs
  ``cat`` on the FIFO for the length of the view: the FIFO is made when the page opens and removed when it closes,
  so nothing listens on the machine otherwise. When the page goes, the recorder's next write fails (it says it is
  still there twice a second), it closes its end, and ``cat`` ends.
- **The numbers and the mode log.** A small shell loop, every :data:`SAMPLE_SECONDS`: the processor's counters,
  memory, temperature and load from ``/proc``, the mode runtime's latest health sample (PAD-1789:
  ``/run/pad-health.now``, every 10 s, with the tick time and each mode's cost) and the new lines of PAD's mode
  log. Shell builtins only, bar one ``sleep``: it costs the machine nothing it would notice.

Both end by themselves after :data:`VIEW_SECONDS` if this side went away without saying so.

:class:`HealthState` takes both and keeps what the page shows: the switches (closed or open now, closings this
game, the last one), the coils (fires this game, the last one), the boards (answering, faults), the last events,
10 minutes of numbers, and the mode log, all on this computer's clock (each stream's own clock is matched to it
from when its lines arrive)."""
from __future__ import annotations

import collections
import os
import struct
import subprocess
import threading
import time

from . import flight_record as fr

LIVE_FIFO = '/run/pad-rec.live'
#: the view's reader on the machine (its shell and the ``cat``), for the stop
PIDFILE = '/run/pad-health.pid'
VIEW_SECONDS = 30 * 60
SAMPLE_SECONDS = 2
#: how far back the charts reach
WINDOW = 10 * 60
MAX_EVENTS = 600
MAX_LOG = 400

_REC = struct.Struct('<IBBHII')

# ---- the machine's side -----------------------------------------------------------------------------------------

#: The recorder's stream: ``cat`` on the FIFO, again after a game restart (the recorder closes, then opens it again),
#: until this side goes (``cat`` fails to write) or is stopped. ``{root}`` is the game's root ('' on a machine).
REC_SCRIPT = r'''trap '' PIPE
P={pidf}; F={root}{fifo}
if read a b < $P 2>/dev/null; then kill $b $a 2>/dev/null; fi
echo "$$" > $P
( sleep {secs}; read a b < $P 2>/dev/null && [ "$a" = $$ ] && kill $b ) >/dev/null 2>&1 </dev/null & t=$!
while :; do
  [ -p $F ] || {{ rm -f $F; mkfifo -m 600 $F 2>/dev/null || mknod $F p 2>/dev/null || {{ echo "PADHEALTH nofifo" >&2; break; }}; }}
  cat $F & c=$!
  echo "$$ $c" > $P
  wait $c || break
done
rm -f $F
read a b < $P 2>/dev/null && [ "$a" = $$ ] && rm -f $P
kill $t 2>/dev/null
'''

#: Stops a view whose machine side is still there (the page closed while ``cat`` waited for a game to start).
STOP_SCRIPT = r'''if read a b < {pidf} 2>/dev/null; then rm -f {pidf}; kill $b $a 2>/dev/null; fi; rm -f {root}{fifo}'''

#: The machine's own numbers, the same on every maker's machine (core/maker_health.py has the other makers' script).
PROC_LINES = r'''  read u x < /proc/uptime && echo "@up $u"
  read c rest < /proc/stat && echo "@cpu $rest"
  while read k v x; do case $k in MemTotal:|MemAvailable:) echo "@mem $k $v";; esac; done < /proc/meminfo
  read tp 2>/dev/null < /sys/class/thermal/thermal_zone0/temp && echo "@temp $tp"
  read l1 x < /proc/loadavg && echo "@load $l1"
'''

#: The numbers and the mode log, every SAMPLE_SECONDS. ``@t`` starts a sample and ``@e`` ends it; the mode log's new
#: lines come between ``@log`` and ``@end``. ``{find}`` sets G (the game, on the rig) and R (its root).
SAMPLE_SCRIPT = r'''trap '' PIPE
n=0; L=; G=; R=
{find_def}
while [ $n -lt {count} ]; do
  n=$((n + 1))
  {find}
  printf '@t %s\n' "$G" || break
''' + PROC_LINES + r'''  H=$R/run/pad-health.now
  [ -r $H ] && while IFS= read -r l; do echo "@h $l"; done < $H
  M=$R{mlog}
  if [ "$L" != "$G." ] && [ -r $M ]; then
    exec 3< $M; L="$G."
    echo @log; tail -n 40 $M; echo; echo @end
    cat <&3 >/dev/null
  elif [ -n "$L" ]; then
    if [ $((n % 30)) = 0 ]; then
      set -- $(ls -iL /proc/$$/fd/3 $M 2>/dev/null)
      [ "$1" != "$3" ] && [ -r $M ] && exec 3< $M
    fi
    echo @log; cat <&3; echo; echo @end
  fi
  echo @e || break
  sleep {every}
done
'''

#: On the rig: the slot's game process (its program is /games/<title>/game; qemu maps it) and its root.
RIG_FIND_DEF = r'''find_game() {
  G=
  for p in /proc/[0-9]*; do
    grep -qs '/game$' $p/maps || continue
    s=$(tr '\0' '\n' < $p/environ 2>/dev/null | sed -n 's/^PAD_SLOT=//p' | head -1)
    [ "${s:-0}" = "%s" ] || continue
    tr '\0' '\n' < $p/environ 2>/dev/null | grep -qs '^LD_PRELOAD=.*hwshim' || continue
    G=${p#/proc/}; return
  done
}'''
RIG_FIND = '[ -n "$G" ] && [ -d /proc/$G ] || find_game; R=; [ -n "$G" ] && R=/proc/$G/root'

#: On a Spike 3 rig (PAD-2147): the run's record names its top process (the namespace s3run starts the game in);
#: the game is the one under it with a program called game mapped. The record is read again at each look, so a
#: restarted run is followed. Its mode log is /connectivity/dump/mode.log: /dump is a link that would resolve
#: against this shell's root, not the game's.
RIG_FIND_DEF_S3 = r'''find_game() {
  G=; t=$(sed -n 's/.*"pid":\([0-9]*\).*/\1/p' '%s' 2>/dev/null); t=${t:-%d}
  [ -n "$t" ] && [ "$t" != 0 ] || return
  for p in /proc/[0-9]*; do
    grep -qs '/game$' $p/maps || continue
    q=${p#/proc/}; n=0
    while [ -n "$q" ] && [ "$q" != 1 ] && [ $n -lt 16 ]; do
      [ "$q" = "$t" ] && { G=${p#/proc/}; return; }
      q=$(sed -n 's/^PPid:[[:space:]]*//p' /proc/$q/status 2>/dev/null); n=$((n + 1))
    done
  done
}'''
MODE_LOG = '/dump/mode.log'
MODE_LOG_S3 = '/connectivity/dump/mode.log'


def offered(maker):
    """Whether *maker*'s machines have the page: every maker with remote access. A Stern sends its flight recorder, the
    others what PAD's runtime writes (core/maker_health.py, PAD-2573)."""
    from . import maker_machines
    return maker == 'stern' or maker in maker_machines.DETECT      # parity: Pedretti's machines have no remote access


def machine_scripts():
    """(records, numbers, stop) shell scripts for a machine over remote access."""
    rec = REC_SCRIPT.format(pidf=PIDFILE, root='', fifo=LIVE_FIFO, secs=VIEW_SECONDS)
    sample = SAMPLE_SCRIPT.format(find_def='', find='G=m', count=VIEW_SECONDS // SAMPLE_SECONDS,
                                  every=SAMPLE_SECONDS, mlog=MODE_LOG)
    return rec, sample, STOP_SCRIPT.format(pidf=PIDFILE, root='', fifo=LIVE_FIFO)


def rig_scripts(slot, game_pid, emu='spike2', record='', top=0):
    """(records, numbers, stop) for rig *slot*'s game (*game_pid*, as the numbers' ``@t`` line names it).
    *emu* ``'spike3'``: a Spike 3 rig, whose game is found under *top* (the pid its run *record* names, the record
    being read again as a path in WSL)."""
    # parity: dispatch, each era finds its game process differently
    s3 = emu == 'spike3'
    pidf = '/tmp/pad-health-%s%d.pid' % ('s3-' if s3 else '', int(slot))
    root = '/proc/%d/root' % int(game_pid) if game_pid else ''
    rec = REC_SCRIPT.format(pidf=pidf, root=root, fifo=LIVE_FIFO, secs=VIEW_SECONDS)
    # parity: dispatch, Spike 3 rigs use their own process and log paths
    if s3:
        clean = ''.join(c for c in str(record or '') if c.isalnum() or c in '/._-')
        find_def = RIG_FIND_DEF_S3 % (clean or '/nonexistent', int(top or 0))
    else:
        find_def = RIG_FIND_DEF % int(slot)
    sample = SAMPLE_SCRIPT.format(find_def=find_def, find=RIG_FIND, count=VIEW_SECONDS // SAMPLE_SECONDS,
                                  # parity: dispatch, Spike 3 rigs use their own process and log paths
                                  every=SAMPLE_SECONDS, mlog=MODE_LOG_S3 if s3 else MODE_LOG)
    return rec, sample, STOP_SCRIPT.format(pidf=pidf, root=root, fifo=LIVE_FIFO)


# ---- the records -----------------------------------------------------------------------------------------------

class Decoder:
    """Records from the stream, as they come: :meth:`feed` takes any bytes and gives back the whole records in
    them, as :class:`flight_record.Event` (a mark with the mode's name the runtime gave it; a session's texts go to
    :attr:`texts`). A new session (the game started again) empties :attr:`texts`."""

    def __init__(self):
        self.buf = b''
        self.texts = {}
        self._parts = collections.defaultdict(dict)
        self._pending = {}

    def feed(self, data):
        self.buf += data
        n = len(self.buf) // 16
        out = []
        for i in range(n):
            ms, kind, node, rid, a, b = _REC.unpack_from(self.buf, i * 16)
            if kind in (fr.SESSION, fr.SESSION_CONT):
                self.texts, self._parts, self._pending = {}, collections.defaultdict(dict), {}
            elif kind == fr.TEXT:
                raw = struct.pack('<II', a, b).split(b'\0')[0].decode('utf-8', 'replace')
                if chr(node) in fr.MARK_TEXT_TAGS:
                    if rid == 0:
                        self._pending = {}
                    self._pending[rid] = raw
                else:
                    self._parts[chr(node)][rid] = raw
                    bits = self._parts[chr(node)]
                    self.texts[chr(node)] = ''.join(bits[k] for k in sorted(bits))
                continue
            elif kind == fr.DATA:
                continue
            ev = fr.Event(ms, kind, node, rid, a, b)
            if kind == fr.MARK and self._pending:
                ev.text = ''.join(self._pending[k] for k in sorted(self._pending))
                self._pending = {}
            out.append(ev)
        self.buf = self.buf[n * 16:]
        return out

    @property
    def title(self):
        parts = self.texts.get('E', '').strip('/').split('/')
        return parts[-2] if len(parts) >= 2 else ''


class Clock:
    """A stream's milliseconds on this computer's clock: the smallest (arrival - ms) seen is the offset (each line
    arrives a little after it happened, never before)."""

    def __init__(self):
        self.off = None

    def see(self, ms, arrived):
        o = arrived - ms / 1000.0
        if self.off is None or o < self.off:
            self.off = o

    def at(self, ms):
        return None if self.off is None else ms / 1000.0 + self.off


# ---- what the page shows ----------------------------------------------------------------------------------------

def _cpu_busy(prev, cur):
    """Percent busy between two ``/proc/stat`` cpu lines' numbers (idle and iowait count as idle)."""
    if not prev or not cur or len(prev) < 4 or len(cur) < 4:
        return None
    total = sum(cur) - sum(prev)
    idle = sum(cur[3:5]) - sum(prev[3:5])
    return None if total <= 0 else max(0.0, min(100.0, 100.0 * (total - idle) / total))


class HealthState:
    """Everything the page shows, fed by :meth:`records` and :meth:`lines`, read by :meth:`snapshot`.
    *names_for*: ``title -> flight_record.names(...)`` (the switch and coil names), asked once a title is known."""

    def __init__(self, names_for=None, clock=time.time):
        self._lock = threading.Lock()
        self._names_for = names_for or (lambda title: {})
        self._time = clock
        self.dec = Decoder()
        self.title = ''
        self.names = {'switch': {}, 'coil': {}}
        self.rec_clock = Clock()
        self.log_clock = Clock()
        self.sessions = 0
        self.levels = {}                   # (node, bit) -> 0/1 on the bus (0 = closed)
        self.hits = collections.Counter()   # closings this game
        self.sw_last = {}                  # (node, bit) -> ms of the last change
        self.fires = collections.Counter()
        self.coil_last = {}
        self.boards = {}                   # node -> {'answering', 'faults'}
        self.counts_from = None            # ms the counts run from
        self.counts_game = False
        self.events = collections.deque(maxlen=MAX_EVENTS)
        self.n = 0                         # events and log lines so far. Each keeps its number: its time can move (Clock)
        self.lost = 0
        self.heard = None                  # this computer's time of the recorder's last word
        self.series = {k: collections.deque() for k in ('cpu', 'mem', 'temp', 'tick', 'load')}
        self.modes = {}                    # name -> deque of (t, percent of the processor)
        self.mode_now = {}
        self.sample = {}
        self.log = collections.deque(maxlen=MAX_LOG)
        self.game_pid = ''
        self._cpu_prev = None
        self._smp = {}
        self._in_log = False
        self._line_buf = ''
        self.state = 'connecting'
        self.note = ''
        self.feed = None                   # another maker's machine (maker_health.MakerFeed): what it sends

    def follow_maker(self, kind, game=''):
        """The machine is *kind*'s, not a Stern: read what those send."""
        from . import maker_health
        with self._lock:
            self.feed = maker_health.MakerFeed(kind, game)

    # -- records
    def records(self, data, arrived=None):
        arrived = self._time() if arrived is None else arrived
        with self._lock:
            for e in self.dec.feed(data):
                # the names before the next record: the hello and the first presses can come in one piece
                if self.dec.title and self.dec.title != self.title:
                    self.title = self.dec.title
                    try:
                        self.names = self._names_for(self.title) or {'switch': {}, 'coil': {}}
                    except Exception:                           # noqa: BLE001 - names are a nicety
                        self.names = {'switch': {}, 'coil': {}}
                self._record(e, arrived)

    def _event(self, e, kind, name, what):
        self.n += 1
        self.events.append((self.sessions, e.ms, kind, name, what, self.n))

    def _reset_counts(self, ms, game):
        self.hits.clear()
        self.fires.clear()
        self.counts_from, self.counts_game = ms, game

    def _record(self, e, arrived):
        k = e.kind
        if k in (fr.SESSION, fr.SESSION_CONT):
            self.sessions += 1
            self.rec_clock = Clock()
            self.levels, self.sw_last, self.coil_last, self.boards = {}, {}, {}, {}
            self._reset_counts(0, False)
            return
        self.rec_clock.see(e.ms, arrived)
        self.heard = arrived
        self.state = 'live'
        sw_names, coil_names = self.names.get('switch', {}), self.names.get('coil', {})
        if k == fr.SWITCH:
            key = (e.node, e.id)
            closed = e.a == 0
            self.levels[key] = e.a
            self.sw_last[key] = e.ms
            if closed:
                self.hits[key] += 1
            self._event(e, 'switch', sw_names.get(key, ''), 'closed' if closed else 'opened')
        elif k == fr.SWSTATE:
            word = e.a | e.b << 32
            for bit in range(64):
                self.levels[(e.node, bit)] = word >> bit & 1
        elif k == SWCOUNT:
            key = (e.node, e.id)
            self.hits[key] = e.a & 0xffff
            self.sw_last[key] = e.b
        elif k == fr.COIL:
            what = e.a & 0xff
            if what in (1, 2):
                key = (e.node, e.id)
                self.fires[key] += 1
                self.coil_last[key] = e.ms
                self._event(e, 'coil', coil_names.get(key, ''), fr.COIL_WHAT[what])
        elif k == COILCOUNT:
            key = (e.node, e.id)
            self.fires[key] = e.a
            self.coil_last[key] = e.b
        elif k == BOARD:
            self.boards[e.node] = {'answering': bool(e.a & 1), 'failing': bool(e.a & 2), 'faults': e.b}
        elif k in (fr.FAULT, fr.FAULTS):
            b = self.boards.setdefault(e.node, {'answering': True, 'failing': False, 'faults': 0})
            if k == fr.FAULT:
                b['faults'] += 0 if e.a in (5, 6) else 1       # a retry and "answered again" are no faults of their own
                if e.a in (1, 2, 3, 4):                        # failing until a right answer comes (6)
                    b['failing'] = True
                if e.a == 1:
                    b['answering'] = False
                elif e.a == 6:
                    b['answering'], b['failing'] = True, False
                what = fr.FAULT_WHAT.get(e.a, 'fault %d' % e.a)
            else:
                b['faults'] += e.a
                what = '%d more "%s"' % (e.a, fr.FAULT_WHAT.get(e.id, e.id))
            self._event(e, 'board', 'board %d' % e.node, what)
        elif k in (fr.OUT, fr.REPLY):
            self._event(e, 'lamp', 'board %d' % e.node,
                        ('sent command %#04x' if k == fr.OUT else 'answered command %#04x') % (e.id & 0xff))
        elif k == fr.MARK:
            if e.node == fr.MARK_GAME_START:
                self._reset_counts(e.ms, True)
            what = fr.MARKS.get(e.node, 'mark %d' % e.node)
            if e.node == fr.MARK_BALL_START:
                what = 'ball %d start' % e.id if e.id else what
            elif e.node == fr.MARK_PLAYER:
                self._event(e, 'mark', 'player %d' % e.id, fr.player_said(e))
                return
            elif e.node == fr.MARK_MODE_RESULT:
                self._event(e, 'mark', e.text, fr.result_said(e))
                return
            self._event(e, 'mark', e.text, what)
        elif k == LIVE:
            if e.id == 1:
                self.counts_from, self.counts_game = e.a, bool(e.b)
            elif e.id == 2:
                self.lost += e.a

    # -- the numbers and the mode log
    def lines(self, text, arrived=None):
        arrived = self._time() if arrived is None else arrived
        with self._lock:
            text = self._line_buf + text
            parts = text.split('\n')
            self._line_buf = parts.pop()
            for line in parts:
                self._line(line.rstrip('\r'), arrived)

    def _line(self, line, arrived):
        if self.feed is not None and self.feed.line(line, arrived):
            return
        if self._in_log:
            if line == '@end':
                self._in_log = False
            elif line.strip():
                self._log_line(line, arrived)
            return
        word, _, rest = line.partition(' ')
        s = self._smp
        if word == '@t':
            self._smp = {'h': []}
            self.game_pid = rest.strip()
        elif word == '@log':
            self._in_log = True
        elif word == '@cpu':
            s['cpu'] = [int(x) for x in rest.split() if x.isdigit()]
        elif word == '@mem':
            k, _, v = rest.partition(' ')
            if v.strip().isdigit():
                s[k.rstrip(':')] = int(v)
        elif word == '@temp' and rest.strip().lstrip('-').isdigit():
            s['temp'] = int(rest) / 1000.0
        elif word == '@load':
            try:
                s['load'] = float(rest)
            except ValueError:
                pass
        elif word == '@h':
            s.setdefault('h', []).append(rest)
        elif word == '@e':
            self._commit(s, arrived)

    def _log_line(self, line, arrived):
        head = line.split(None, 1)
        ms = int(head[0]) if head and head[0].isdigit() else None
        if ms is not None:
            self.log_clock.see(ms, arrived)
            text = head[1] if len(head) > 1 else ''
        else:
            text = line
        self.n += 1
        self.log.append((ms, arrived, text, self.n))

    def _commit(self, s, t):
        from . import machine_care
        if self.feed is not None:
            self.state, self.heard = 'live', t
        busy = _cpu_busy(self._cpu_prev, s.get('cpu'))
        self._cpu_prev = s.get('cpu') or self._cpu_prev
        sample, modes = machine_care.parse_health(s.get('h', []))
        self.sample = sample
        tot, avail = s.get('MemTotal'), s.get('MemAvailable')
        mem = 100.0 * (tot - avail) / tot if tot and avail is not None else None
        temp = s.get('temp')
        if temp is None and (sample.get('temp') or '').isdigit():
            temp = int(sample['temp']) / 1000.0
        tick = sample.get('tick', '-').split('/')
        tick = int(tick[0]) / 1000.0 if len(tick) == 3 and tick[0].isdigit() and int(tick[2] or 0) else None
        for key, val in (('cpu', busy), ('mem', mem), ('temp', temp), ('tick', tick), ('load', s.get('load'))):
            if val is not None:
                self.series[key].append((t, round(val, 2)))
        self.mem_avail = avail
        self.mode_now = {}
        for m in modes:
            us = int(m['us']) if m.get('us', '').isdigit() else 0
            pct = us / 1e5                    # the last 10 s's time, as a share of one processor
            self.modes.setdefault(m['name'], collections.deque()).append((t, round(pct, 3)))
            self.mode_now[m['name']] = {'pct': round(pct, 3), 'calls': m.get('calls', ''),
                                        'max_ms': round(int(m['max']) / 1000.0, 2) if m.get('max', '').isdigit()
                                        else None}
        cut = t - WINDOW
        for d in list(self.series.values()) + list(self.modes.values()):
            while d and d[0][0] < cut:
                d.popleft()
        for name in [n for n, d in self.modes.items() if not d]:
            del self.modes[name]

    # -- for the page
    def snapshot(self, events=300):
        now = self._time()
        with self._lock:
            sw_names, coil_names = self.names.get('switch', {}), self.names.get('coil', {})
            at = self.rec_clock.at

            def ago(ms):
                t = at(ms) if ms is not None else None
                return None if t is None else round(max(0.0, now - t), 1)

            keys = set(sw_names) | set(self.hits) | set(self.sw_last)
            switches = [{'node': n, 'bit': b, 'name': sw_names.get((n, b), ''),
                         'closed': None if (n, b) not in self.levels else self.levels[(n, b)] == 0,
                         'hits': self.hits.get((n, b), 0), 'ago': ago(self.sw_last.get((n, b)))}
                        for n, b in sorted(keys)]
            ckeys = set(coil_names) | set(self.fires)
            coils = [{'node': n, 'idx': i, 'name': coil_names.get((n, i), ''), 'fires': self.fires.get((n, i), 0),
                      'ago': ago(self.coil_last.get((n, i)))} for n, i in sorted(ckeys)]
            evs = []
            for sess, ms, kind, name, what, n in list(self.events)[-events:]:
                if sess != self.sessions:
                    continue
                t = at(ms)
                evs.append({'n': n, 't': None if t is None else round(t, 3), 'k': kind, 'name': name, 'what': what})
            log = []
            for ms, arrived, text, n in self.log:
                t = self.log_clock.at(ms) if ms is not None else arrived
                log.append({'n': n, 't': round(t if t is not None else arrived, 3), 'text': text})
            series = {k: [[round(t, 1), v] for t, v in d] for k, d in self.series.items()}
            modes = sorted(({'name': n, 'series': [[round(t, 1), v] for t, v in d],
                             **self.mode_now.get(n, {'pct': None})} for n, d in self.modes.items()),
                           key=lambda m: -(m.get('pct') or 0))
            quiet = None if self.heard is None else round(now - self.heard, 1)
            out = {'state': self.state, 'note': self.note, 'title': self.title, 'now': round(now, 3),
                   'quiet': quiet, 'lost': self.lost,
                   'counts_since': ago(self.counts_from) if self.counts_from is not None else None,
                   'counts_game': self.counts_game,
                   'switches': switches, 'coils': coils,
                   'boards': [{'node': n, **b} for n, b in sorted(self.boards.items())],
                   'events': evs, 'log': log, 'series': series, 'modes': modes,
                   'has_runtime': bool(self.sample), 'game_pid': self.game_pid,
                   'mem_avail_mb': round(self.mem_avail / 1024) if getattr(self, 'mem_avail', None) else None}
            return out if self.feed is None else self.feed.fill(out, now, events)


# the recorder's live-only records (pad-rec.c)
LIVE, BOARD, SWCOUNT, COILCOUNT = 0x72, 0x42, 0x12, 0x21


# ---- where the streams come from ---------------------------------------------------------------------------------

class _Source:
    """Two streams into a :class:`HealthState` on threads of their own, until :meth:`stop`."""

    def __init__(self, state, log=None):
        self.state = state
        self._log = log or (lambda *a, **k: None)
        self._stop = threading.Event()
        self._threads = []

    def _pump(self, read, sink, what):
        try:
            while not self._stop.is_set():
                got = read()
                if not got:
                    break
                sink(got)
        except Exception as e:                                  # noqa: BLE001 - said on the page
            if not self._stop.is_set():
                self._log('Machine health: the %s stopped (%s).' % (what, str(e) or type(e).__name__), 'info')
        finally:
            self._ended(what)

    def _ended(self, what):
        if not self._stop.is_set() and what == 'records':
            with self.state._lock:
                self.state.state = 'ended'

    def _spawn(self, read, sink, what):
        th = threading.Thread(target=self._pump, args=(read, sink, what), name='machine-health-' + what,
                              daemon=True)
        th.start()
        self._threads.append(th)

    def stopped(self):
        return self._stop.is_set()


class RemoteSource(_Source):
    """A machine over remote access (``remote_send.connect``): two sessions on its one connection."""

    def __init__(self, address, state, log=None, connect=None):
        super().__init__(state, log)
        from . import remote_send
        self.machine = (connect or remote_send.connect)(address)
        from . import machine_care
        self._chans = []
        self.maker = machine_care.kind(self.machine)
        if self.maker == 'stern':          # parity: dispatch, the other makers have no flight recorder to listen to
            self.rec, self.sample, self.stop_cmd = machine_scripts()
            return
        from . import maker_health
        # through sh with a whole PATH: the login's own shell and the server's PATH are the maker's choice
        self.rec, self.stop_cmd = '', ''
        self.sample = '/bin/sh -c ' + remote_send._q(
            'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; export PATH\n'
            + maker_health.script(self.maker))
        state.follow_maker(self.maker, machine_care.game_on(self.machine))

    def _open(self, script):
        chan = self.machine.t.open_session()
        chan.settimeout(None)
        chan.exec_command(script)
        chan.shutdown_write()
        self._chans.append(chan)
        return chan

    def start(self):
        rec = self._open(self.rec) if self.rec else None
        smp = self._open(self.sample)
        if rec is not None:
            self._spawn(lambda: rec.recv(1 << 16), self.state.records, 'records')
        self._spawn(lambda: smp.recv(1 << 14), lambda b: self.state.lines(b.decode('utf-8', 'replace')), 'numbers')
        return self

    def _ended(self, what):
        # another maker's machine sends one stream: when it ends, so does the view
        super()._ended(what if self.rec else 'records')

    def stop(self):
        self._stop.set()
        for c in self._chans:
            try:
                c.close()
            except Exception:                                   # noqa: BLE001 - closing
                pass
        try:
            if self.stop_cmd:              # another maker's loop leaves nothing behind and ends by itself
                self.machine.sh(self.stop_cmd, timeout=20, check=False)
        except Exception:                                       # noqa: BLE001 - the connection may be gone
            pass
        try:
            self.machine.close()
        except Exception:                                       # noqa: BLE001
            pass


def _no_window():
    return getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class RigSource(_Source):
    """The emulator's game on rig *slot*: the same two streams, from WSL as root (the game's ``/run`` is its own,
    reached through ``/proc/<pid>/root``). The numbers' loop finds the game; when it is there (again, after a
    restart) the records' stream is started for it."""

    def __init__(self, slot, state, log=None, distro=None, emu='spike2', record='', top=0):
        super().__init__(state, log)
        self.slot = int(slot or 0)
        self.emu, self.record, self.top = emu or 'spike2', record or '', int(top or 0)
        if distro is None:
            from . import runtime
            distro = runtime.wsl_distro()
        self.distro = distro
        self._procs = []
        self._pid = None
        self._rec = None

    def _wsl(self, script):
        cmd = ['wsl.exe'] + (['-d', self.distro] if self.distro else []) + ['-u', 'root', '--exec', 'sh', '-c',
                                                                           script]
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=_no_window())
        self._procs.append(p)
        return p

    def start(self):
        _, sample, _ = rig_scripts(self.slot, 0, self.emu, self.record, self.top)
        smp = self._wsl(sample)
        self._spawn(lambda: smp.stdout.read1(1 << 14) if hasattr(smp.stdout, 'read1') else smp.stdout.read(4096),
                    self._numbers, 'numbers')
        return self

    def _numbers(self, b):
        self.state.lines(b.decode('utf-8', 'replace'))
        pid = self.state.game_pid
        if pid.isdigit() and pid != self._pid and not self.stopped():
            self._pid = pid
            self._start_rec(int(pid))

    def _start_rec(self, pid):
        old = self._rec
        if old is not None:
            self._kill(old)
        rec, _, self._stop_cmd = rig_scripts(self.slot, pid, self.emu, self.record, self.top)
        p = self._rec = self._wsl(rec)
        self._spawn(lambda: p.stdout.read1(1 << 16), self.state.records, 'records')

    def _ended(self, what):
        if what == 'records' and self._rec is not None and self._rec.poll() is None:
            return
        if what == 'records':                    # the game went: the numbers' loop finds the next one
            return
        super()._ended(what)

    @staticmethod
    def _kill(p):
        try:
            p.kill()
        except Exception:                                       # noqa: BLE001
            pass

    def stop(self):
        self._stop.set()
        for p in self._procs:
            self._kill(p)
        stop = getattr(self, '_stop_cmd', None)
        if stop:
            try:
                subprocess.run(['wsl.exe'] + (['-d', self.distro] if self.distro else []) +
                               ['-u', 'root', '--exec', 'sh', '-c', stop], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=20, creationflags=_no_window())
            except Exception:                                   # noqa: BLE001
                pass


# ---- names, positions and the rig's games ------------------------------------------------------------------------

def _wsl_path(win):
    """``C:\\Users\\x\\.pad-rig\\f`` -> ``/mnt/c/Users/x/.pad-rig/f``: a Windows file as WSL reads it."""
    win = str(win or '').replace('\\', '/')
    if len(win) > 1 and win[1] == ':':
        return '/mnt/%s%s' % (win[0].lower(), win[2:])
    return win


def _spike3_runs(now=None):
    """Spike 3 rig runs up now (PAD-2147): s3run's ``spike3-N.run`` records, kept fresh by its beater."""
    import glob
    import json
    from . import rigslot
    now = now or time.time()
    out = []
    for path in sorted(glob.glob(os.path.join(rigslot.board_dir(), 'spike3-*.run'))):
        try:
            if now - os.path.getmtime(path) > rigslot.RUN_FRESH_S:
                continue
            with open(path, encoding='utf-8') as f:
                rec = json.loads(f.readline() or 'null')
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or not rec.get('game') or not str(rec.get('pid', '')).isdigit():
            continue
        out.append({'slot': int(rec.get('slot') or 0), 'game': str(rec['game']), 'distro': rec.get('distro') or '',
                    'root': rec.get('root') or '', 'emu': 'spike3', 'pid': int(rec['pid']),
                    'record': _wsl_path(path)})
    return out


def rig_runs():
    """The emulator's games up now: ``[{'slot', 'game', 'distro', 'root', 'emu'}]`` from the rig board (a run
    record watch.sh keeps fresh; a stale one is a run that has gone). Spike 3 rigs (PAD-2147) carry ``'pid'`` and
    ``'record'`` too, and their slots are their own numbering."""
    import json
    from . import rigslot
    out = []
    try:
        rows = rigslot.board()
    except Exception:                                           # noqa: BLE001 - no board, no runs
        return out
    for row in rows:
        run = row.get('run')
        if not run or run.get('stale') or not run.get('game'):
            continue
        try:
            with open(os.path.join(rigslot.board_dir(), 'slot-%d.run' % row['slot']), encoding='utf-8') as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        # parity: dispatch, Spike 3 rig runs are listed on their own path
        if rec.get('emu', 'spike2') != 'spike2':
            continue
        out.append({'slot': row['slot'], 'game': run['game'], 'distro': rec.get('distro') or run.get('distro') or '',
                    'root': rec.get('root') or '', 'emu': 'spike2'})
    try:
        out += _spike3_runs()
    except Exception:                                           # noqa: BLE001 - Spike 2's rigs still show
        pass
    return out


def _win_path(distro, posix):
    return '\\\\wsl.localhost\\%s%s' % (distro, posix.replace('/', '\\'))


def tables_dir(title, runs=None):
    """A folder with *title*'s rig tables (switch_list.txt, device_xy.txt, playfield.png) that this computer can
    read, or ''. The emulator makes them when it first runs a title; any rig's copy will do."""
    if not title:
        return ''
    for run in (rig_runs() if runs is None else runs):
        # parity: dispatch, Spike 3 rigs keep one game's tables
        if run.get('emu') == 'spike3' and run.get('game') != title:
            continue
        if run.get('distro') and run.get('root'):
            # parity: dispatch, Spike 2 and Spike 3 rigs keep tables in different places
            # a Spike 3 rig's bridge (PAD-2147) keeps its game's tables in <slot>/tables/game
            d = _win_path(run['distro'], run['root'].rstrip('/') + ('/tables/game' if run.get('emu') == 'spike3'
                                                                     else '/dump/tables/' + title))
            try:
                if os.path.isfile(os.path.join(d, 'switch_list.txt')):
                    return d
            except OSError:
                continue
    return ''


def names_for_title(title, runs=None):
    """The switch and coil names of a title (godzilla_le); empty maps when this computer has no tables for it
    (the page then names them by board and bit)."""
    return fr.names(tables_dir(title, runs))


def playfield(tables, width=520):
    """The playfield picture and where each switch is on it: ``{'art': data URL, 'w', 'h', 'at': {'node/bit':
    [x, y]}}``, or None. Positions are the device table's (device_xy.txt) joined to the switch list by name."""
    if not tables:
        return None
    png = os.path.join(tables, 'playfield.png')
    xy = os.path.join(tables, 'device_xy.txt')
    if not (os.path.isfile(png) and os.path.isfile(xy)):
        return None
    try:
        import base64
        import io
        from PIL import Image
        fr._emu_tools()
        import devicexy
        import switchxy
        where = {r['name'].upper(): r for r in devicexy.read_table(xy) if r.get('kind', r.get('class')) == 'switch'}
        listed = switchxy.read_list(os.path.join(tables, 'switch_list.txt'))
        img = Image.open(png)
        w0, h0 = img.size
        scale = width / float(w0)
        img = img.convert('RGB').resize((width, max(1, round(h0 * scale))))
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=80)
        at = {}
        for name, (_sid, node, bit) in listed.items():
            r = where.get(name.upper())
            if r is not None:
                at['%d/%d' % (node, bit)] = [round((r['x'] + r.get('w', 0) / 2.0) * scale, 1),
                                             round((r['y'] + r.get('h', 0) / 2.0) * scale, 1)]
        if not at:
            return None
        return {'art': 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii'),
                'w': img.size[0], 'h': img.size[1], 'at': at}
    except Exception:                                           # noqa: BLE001 - the list still shows them
        return None
