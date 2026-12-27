"""The game history of a machine that keeps an input trace (PAD-2490): core/machine_history.py's other recorder.

A Stern machine writes one file a game. PAD's runtime on a Jersey Jack, Spooky, American Pinball, Dutch Pinball,
Barrels of Fun or Pinball Brothers machine writes all its games to one text file, which moves to ``.1`` past 2 MB. This
module knows where that file is on each maker's machine, reads what was added since the last collect, and has
core/trace_record.py make a file a game of it. Everything after that (the index, the cap, Play statistics, the
timeline) is the Stern machines' own code.

What was read already is remembered as ``[{head, done}]`` in the history's state: a trace file is known by its first
bytes, so it is still the same file after it moved to ``.1``, and *done* is the end of its last finished game. A game cut
short or still being played is read again next time. A file emptied or started again has another head: read whole.

Recording is turned off with the switch the runtimes already have (``no_input_trace`` in the modes folder; on Jersey
Jack ``input_trace = 0`` in title.cfg). A runtime looks at it when the game program starts.
"""
from . import trace_record
from .maker_machines import PB_GAMEDIR

HEAD = 512
HEADS_KEPT = 8
#: a trace file not written for this long holds no game being played (the runtimes write every 2 s in a game)
QUIET_S = 600
#: how many names the history remembers it dropped: the machine may still hold those games
DROPPED_KEPT = 2000

_JJP_CFG = '/jjpe/gen1/padmodes/modes/title.cfg'
_BOF = '/home/pinball/.local/share/godot/app_userdata'
#: maker: the shell that sets ``T`` (the trace file) and ``M`` (the folders whose ``no_input_trace`` turns it off)
PLACES = {
    'jjp': 'T=/jjpe/temp/pad_input_trace.log; M=/jjpe/gen1/padmodes/modes',
    'spooky': 'T=/game/logs/pad_input_trace; M=$(find /game -maxdepth 6 -type d -path "*/pad/modes" 2>/dev/null)',
    'ap': 'T=/game/logs/pad_input_trace; M=$(find /game -maxdepth 6 -type d -path "*/pad/modes" 2>/dev/null)',
    'dp': 'T=/home/dp/game/logs/pad_input_trace; '
          'M=$(find /home/dp/game -maxdepth 6 -type d -name modes -path "*/pad/*" 2>/dev/null)',
    'bof': 'T=$(ls -t %s/*/pad/pad_input_trace 2>/dev/null | head -n 1); M=$(ls -d %s/*/pad/modes 2>/dev/null)'
           % (_BOF, _BOF),
    'pb': PB_GAMEDIR + '; T="$G/pad/vm/pad_input_trace"; M=$(ls -d "$G/pad/vm" 2>/dev/null)',
}
_JJP_OFF = r"grep -qiE '^[[:space:]]*input_trace[[:space:]=]*(0|off|no)' %s 2>/dev/null" % _JJP_CFG

_LOOK = ('; echo "NOW $(date +%%s)"; [ -n "$M" ] && echo REC; %s && echo OFF; '
         '[ -n "$T" ] && for f in "$T.1" "$T"; do [ -f "$f" ] && '
         'echo "FILE $(date -r "$f" +%%s 2>/dev/null || echo 0) $(wc -c < "$f") $(grep -ac "^\\[trace\\].* game [0-9]* start at" "$f") $f"; '
         'done; true')
_OFF_FILE = '{ o=1; for d in $M; do [ -e "$d/no_input_trace" ] || o=; done; [ -n "$M" ] && [ -n "$o" ]; }'


def has(kind):
    """True when a machine of maker *kind* keeps its games in an input trace."""
    return kind in PLACES


def look_script(kind):
    return PLACES[kind] + _LOOK % (_JJP_OFF if kind == 'jjp' else _OFF_FILE)


def parse_look(text):
    """:func:`look_script`'s answer, in the shape of machine_history.parse_look; ``traces`` is
    ``[{'path', 'size', 'games', 'written'}]``, the older file first."""
    out = {'recorder': False, 'folder': False, 'off': False, 'budget_kb': None, 'now': None, 'state': '',
           'skipped': 0, 'files': {}, 'traces': []}
    for line in (text or '').splitlines():
        line = line.strip()
        if line == 'REC':
            out['recorder'] = True
        elif line == 'OFF':
            out['off'] = True
        elif line.startswith('NOW ') and line[4:].strip().isdigit():
            out['now'] = int(line[4:])
        elif line.startswith('FILE '):
            parts = line.split(None, 4)
            if len(parts) == 5 and all(p.isdigit() for p in parts[1:4]):
                out['traces'].append({'written': int(parts[1]), 'size': int(parts[2]), 'games': int(parts[3]),
                                      'path': parts[4]})
                out['recorder'] = out['folder'] = True
    return out


def look(machine, kind):
    from . import machine_care
    return parse_look(machine_care._sh(machine, look_script(kind), 40))


def _live(seen, trace):
    """Whether *trace* is being written now: the newest file, and written in the last :data:`QUIET_S`."""
    if trace is not seen['traces'][-1] or trace['path'].endswith('.1'):
        return False
    return not (trace['written'] and seen['now']) or seen['now'] - trace['written'] <= QUIET_S


def _bytes(machine, command):
    from . import machine_screen
    return machine_screen._bytes_of(machine, command, 300)


def fetch(machine, seen, known=()):
    """What the traces of *seen* hold past what *known* (``[{'head': hex, 'done': n}]``) says was read:
    ``([(file name, record bytes)] oldest first, the new *known*)``."""
    from .machine_care import _quote
    games, known = [], [dict(k) for k in known if isinstance(k, dict) and k.get('head')]
    for t in seen['traces']:
        if not t['size']:
            continue
        path = _quote(t['path'])
        n = min(HEAD, t['size'])
        head = _bytes(machine, 'head -c %d %s 2>/dev/null' % (n, path))
        if len(head) != n:
            continue
        entry = None
        for k in known:
            old = bytes.fromhex(k['head'])
            if head.startswith(old) and k.get('done', 0) <= t['size']:
                entry = k
        done = entry['done'] if entry else 0
        raw = _bytes(machine, 'head -c %d %s 2>/dev/null; tail -c +%d %s 2>/dev/null' % (n, path, done + 1, path))
        if raw[:n] != head:
            continue                            # the file moved to .1 meanwhile: the next pass reads it there
        more, used = trace_record.split(raw[n:], _live(seen, t))
        games += more
        if entry in known:
            known.remove(entry)
        known.append({'head': head.hex(), 'done': done + used})
    return games, known[-HEADS_KEPT:]


def games(machine, seen):
    """``{file name: record bytes}`` of every game the machine's traces hold now (Grab logs)."""
    return dict(fetch(machine, seen)[0])


def set_recording(machine, kind, on):
    from . import machine_care
    if kind == 'jjp':
        # one line of its own, whatever title.cfg ends with; a machine without title.cfg has no recorder to turn off
        script = ("F=%s; [ -f $F ] || exit 0; sed -i '/^[[:space:]]*input_trace/d' $F; " % _JJP_CFG
                  + ("" if on else "[ -z \"$(tail -c 1 $F)\" ] || echo >> $F; echo 'input_trace = 0' >> $F; ") + "sync")
    else:
        script = PLACES[kind] + '; for d in $M; do %s "$d/no_input_trace"; done; sync' % ('rm -f' if on else 'touch')
    machine_care._sh(machine, script, 40)


def wipe(machine, kind):
    """Empty the machine's traces (the runtimes add to the file, so the game goes on). Returns the games they held."""
    from . import machine_care
    seen = look(machine, kind)
    machine_care._sh(machine, PLACES[kind] + '; [ -n "$T" ] && { rm -f "$T.1"; [ -f "$T" ] && : > "$T"; sync; }', 40)
    return sum(t['games'] for t in seen['traces'])


#: the runtime's crash log lies by its mode log: beside the trace, or in the pad folder the modes are in
_CRASHES = ('; for d in "$(dirname "${T:-/none/x}")" $M $(for m in $M; do dirname "$m"; echo "$(dirname "$m")/vm"; done); do '
            'for f in "$d/pad_crash.log.1" "$d/pad_crash.log"; do [ -f "$f" ] && echo "$f"; done; done; true')


def crash_script(kind):
    """Lists the crash logs on *kind*'s machine, one path a line."""
    return PLACES[kind] + _CRASHES


def crash_files(machine, kind):
    """The crash logs (``pad_crash.log`` and the older part, ``.1``) PAD's runtime keeps on *machine*, by their paths."""
    if not has(kind):
        return []
    from .machine_care import _sh
    return list(dict.fromkeys(p for p in _sh(machine, crash_script(kind), 60).splitlines() if p.startswith('/')))
