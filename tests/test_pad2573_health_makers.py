"""PAD-2573: Machine health on every maker with remote access: the live feed that reads what PAD's runtime writes."""
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import machine_health as mh
from pinball_decryptor.core import maker_health, maker_machines, trace_record

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = 1_800_000_000.0                    # this computer's clock; the machine's is 1000 s behind and says another day
EPOCH = 1_799_999_000
STAMP = '2027-01-15 03:03:20'
PB = ('pb', 'queen', '2.1G', ' (pb')


def state(kind, game=''):
    t = {'now': NOW}
    s = mh.HealthState(clock=lambda: t['now'])
    s.follow_maker(kind, game)
    s.t = t
    return s


def look(s, up=5000.0, files='trace=1 health=1 log=1'):
    say(s, '@t m\n@now %d %s\n@files %s\n@up %.2f\n@cpu 1 2 3 4 5\n@load 0.5\n' % (EPOCH + s.t['now'] - NOW, STAMP, files, up))


def say(s, text):
    s.lines(text, arrived=s.t['now'])


def block(s, tag, text):
    say(s, '@%s\n%s\n@end\n' % (tag, text))


def start(kind, title, version, ms, n=1, high=80):
    tail = '' if kind == 'jjp' else ', %s arm' % kind
    return '[trace] %d ms game %d start at %d - %s %s, switches 0..%d%s\n' % (ms, n, EPOCH, title, version, high, tail)


def names(rows):
    return {r['name']: r for r in rows if r['name']}


@pytest.mark.parametrize('kind,title,version,sw,name', [
    ('pb', 'queen', '2.1G', 0, 'Right Ramp Made'),
    ('spooky', 'scooby_doo', '2025.12.01.09', 0, 'Right Spinner'),
    ('bof', 'labyrinth', '2026.01.30', None, ''),
    ('bof', 'bonjovi', '2026.10.01', 1000, 'Interlock'),
    ('ap', 'houdini', '21.10.25', None, ''),
    ('dp', 'big_lebowski', '1.15', 34, 'VUK'),
])
def test_a_game_shows_switch_by_switch(kind, title, version, sw, name):
    port = trace_record.port_names(kind, title, version)
    if sw is None:
        sw = next(n for n in sorted(port) if trace_record.plain_name(port[n]))
        name = trace_record.plain_name(port[sw])
    s = state(kind)
    look(s)
    say(s, '@new tr %d\n' % (EPOCH - 1))
    block(s, 'tr', start(kind, title, version, 100000) + '[swstate] 100000 ms closed %d\n' % sw)
    snap = s.snapshot()
    row = names(snap['switches'])[name]
    assert row['closed'] is True and row['hits'] == 0 and snap['counts_game'] is True
    s.t['now'] += 2
    block(s, 'tr', '[sw] 101000 ms -%dh\n[sw] 101500 ms +%dh\n' % (sw, sw))
    say(s, '@e\n')
    snap = s.snapshot()
    row = names(snap['switches'])[name]
    assert snap['state'] == 'live' and snap['maker'] == kind
    assert row['closed'] is True and row['hits'] == 1 and row['fresh'] and row['ago'] < 2
    assert [(e['k'], e['what']) for e in snap['events']] == [('mark', 'game start'), ('switch', 'opened'), ('switch', 'closed')]
    assert snap['events'][-1]['name'] == name
    assert abs(snap['events'][-1]['t'] - (NOW + 1.5)) < 1.1
    assert snap['title'] and snap['has'] == {'trace': True, 'coils': snap['has']['coils'], 'boards': False, 'modes': False,
                                             'pad': True, 'running': None}


def test_jjp_says_its_own_names_and_its_mode_log_starts_modes():
    s = state('jjp')
    look(s, up=5000.0)
    say(s, '@new tr %d\n@new lg %d\n' % (EPOCH, EPOCH))
    # JJP counts from the machine's start: the exact place on the clock, not the start line's whole second
    block(s, 'tr', '[sw] 4998500 ms +3\n' + start('jjp', 'GodFather', '2.01', 4999000)
          + '[swmap] 4999000 ms 3=1.8.START_BUTTON,4=1.16i.left_ramp_make\n[swstate] 4999000 ms closed 3,4\n')
    block(s, 'lg', '[jjpmodes 4999.500] "My Mode" started (switch)\n')
    block(s, 'lg', '')
    s.t['now'] += 2
    block(s, 'tr', '[sw] 5001000 ms -3-4\n')
    snap = s.snapshot()
    sw = names(snap['switches'])
    assert sw['Left Ramp Made']['closed'] is False and sw['Left Ramp Made']['hits'] == 0
    ev = {(e['name'], e['what']): e['t'] for e in snap['events']}
    assert ev[('Left Ramp Made', 'opened')] == NOW + 1.0
    assert ev[('My Mode', 'mode start')] == NOW - 0.5
    assert snap['log'][0] == {'n': snap['log'][0]['n'], 't': NOW - 0.5, 'text': '"My Mode" started (switch)'}


HEALTH = ('[health] 2027-01-15 03:03:10 proc pid %d, up %d s, switch edges 9, coil fires 9, starts 1\n'
          '[sw] 0 on 7 off 7 last 90000 ms\n[coil] A pulses 2 holds 1 rule fires 4 (switch 3) last 95000 ms\n')


def test_the_health_log_counts_between_games_and_never_twice():
    s = state('pb', 'queen')
    look(s)
    block(s, 'hl', HEALTH % (77, 100))
    snap = s.snapshot()
    sw = names(snap['switches'])['Right Ramp Made']
    # written 10 s ago, up 100 s then: the switch closed 90 s after the start, 20 s ago
    assert (sw['hits'], sw['ago'], sw['closed']) == (7, 20.0, None)
    assert snap['counts_game'] is False and snap['counts_since'] == 110.0
    coil = next(c for c in snap['coils'] if c['idx'] == 10)
    assert coil['fires'] == 7 and coil['ago'] == 15.0 and coil['name']
    say(s, '@new tr %d\n' % EPOCH)
    block(s, 'tr', start('pb', 'queen', '2.1G', 5000000) + '[swstate] 5000000 ms closed \n[sw] 5000100 ms +0h\n')
    assert names(s.snapshot()['switches'])['Right Ramp Made']['hits'] == 1             # this game's alone
    s.t['now'] += 5
    block(s, 'tr', '[trace] 5004000 ms ball_end 1 player 1 scores 5\n[trace] 5004500 ms game 1 over scores 5 0 0 0\n')
    snap = s.snapshot()
    assert names(snap['switches'])['Right Ramp Made']['hits'] == 7 and snap['counts_game'] is False
    assert [e['what'] for e in snap['events']][-2:] == ['ball 1 end', 'game over']


def test_a_game_program_that_stops_is_said():
    s = state('pb', 'queen')
    look(s)
    block(s, 'hl', HEALTH % (77, 100))
    block(s, 'hl', '')
    snap = s.snapshot()
    assert snap['has']['running'] is False and snap['events'][-1]['what'] == 'the game program stopped'
    block(s, 'hl', HEALTH % (78, 5))
    snap = s.snapshot()
    assert snap['has']['running'] is True and snap['events'][-1]['what'] == 'the game program started'
    assert sum(e['what'] == 'the game program stopped' for e in snap['events']) == 1


def test_yesterdays_unfinished_game_is_not_shown_as_played():
    s = state('spooky', 'scooby_doo')
    look(s)
    say(s, '@new tr %d\n' % (EPOCH - 80000))
    block(s, 'tr', start('spooky', 'scooby_doo', '2025.12.01.09', 9000) + '[swstate] 9000 ms closed 0\n[sw] 9100 ms +1\n')
    snap = s.snapshot()
    assert snap['events'] == [] and snap['counts_game'] is False
    assert all(r['closed'] is None and not r['hits'] for r in snap['switches'])
    s.t['now'] += 2                              # it is played after all
    block(s, 'tr', '[sw] 90000 ms -1\n')
    snap = s.snapshot()
    assert snap['counts_game'] is True and names(snap['switches'])['Left Spinner']['ago'] == 0.0


def test_the_last_games_hits_stay_up_where_the_health_log_has_no_switches():
    # Dune on the rig: "switch edges 0, coil fires 0" after a whole game
    s = state('bof', 'dune')
    look(s)
    say(s, '@new tr %d\n' % EPOCH)
    block(s, 'tr', start('bof', 'dune', '2026.11.10', 9000) + '[swstate] 9000 ms closed 12\n[sw] 9100 ms +59h\n[sw] 9200 ms -59h\n')
    snap = s.snapshot()
    assert names(snap['switches'])['Sling Left']['hits'] == 1 and snap['counts_last'] is False
    block(s, 'tr', '[trace] 9900 ms game 1 over scores 10 0 0 0\n')
    snap = s.snapshot()
    assert names(snap['switches'])['Sling Left']['hits'] == 1
    assert snap['counts_game'] is False and snap['counts_last'] is True and snap['has']['coils'] is False


def test_a_line_that_comes_in_two_pieces_and_a_new_file():
    s = state('pb', 'queen')
    look(s)
    say(s, '@new tr %d\n' % EPOCH)
    block(s, 'tr', start('pb', 'queen', '2.1G', 1000) + '[sw] 1100 m')
    block(s, 'tr', 's +0h\n[sw] 12')
    assert names(s.snapshot()['switches'])['Right Ramp Made']['hits'] == 1
    say(s, '@new tr\n')                          # the file went to .1: the half line with it
    block(s, 'tr', start('pb', 'queen', '2.1G', 2000, n=2) + '[sw] 2100 ms +0h\n[sw] 2200 ms -0h\n[sw] 2300 ms +0h\n')
    assert names(s.snapshot()['switches'])['Right Ramp Made']['hits'] == 2


def test_bon_jovis_board_numbers_are_not_taken_for_its_switches():
    s = state('bof', 'bonjovi')
    look(s)
    block(s, 'hl', HEALTH % (77, 100))
    snap = s.snapshot()
    assert not any(r['hits'] for r in snap['switches']) and snap['coils'][0]['fires'] == 7


@pytest.mark.parametrize('key,title', [('mm_remake', 'Medieval Madness'), ('pulp_fiction', 'Pulp Fiction'),
                                       ('cactus_canyon', 'Cactus Canyon')])
def test_chicago_gaming_shows_its_health_logs_counts_by_name(key, title):
    s = state('cgc', key)
    look(s, files='trace= health=1 log=1')
    port = maker_health._port('cgc', maker_health.port_key('cgc', key))
    sw, coil = list(port['switch_ids'].values())[3], list(port['coil_ids'].values())[2]
    block(s, 'hl', '[health] 2027-01-15 03:03:10 emumm pid 9, up 100 s, x\n[sw] %d on 3 off 3 last 1000 ms\n'
                   '[coil] %X pulses 5 holds 0 rule fires 0 (switch -1) last 2000 ms\n' % (sw, coil))
    say(s, '@new lg %d\n' % EPOCH)
    block(s, 'lg', 'rules loaded\n')
    snap = s.snapshot()
    assert snap['title'] == title and snap['has']['trace'] is False
    assert [r['hits'] for r in snap['switches'] if r['hits']] == [3]
    assert [(c['fires'], c['name'].startswith('Coil ')) for c in snap['coils'] if c['fires']] == [(5, False)]
    assert snap['log'][0]['text'] == 'rules loaded'


def test_a_mode_logs_own_times():
    s = state('spooky')
    look(s)
    say(s, '@new lg %d\n' % EPOCH)
    block(s, 'lg', '2027-01-15T03:03:10 one\n03:03:15.500 two\nno time\n')
    s.t['now'] += 2
    block(s, 'lg', 'live\n')
    assert [(x['t'], x['text']) for x in s.snapshot()['log']] == [
        (NOW - 10, 'one'), (NOW - 4.5, 'two'), (None, 'no time'), (NOW + 2, 'live')]


def test_a_machine_without_pads_modes_still_has_its_readings():
    s = state('ap', 'houdini')
    look(s, files='trace= health= log=')
    say(s, '@mem MemTotal: 1000\n@mem MemAvailable: 250\n@e\n')
    snap = s.snapshot()
    assert snap['state'] == 'live' and snap['has']['pad'] is False and snap['events'] == [] and snap['log'] == []
    assert snap['series']['mem'][-1][1] == 75.0 and snap['series']['load'][-1][1] == 0.5


def test_who_is_offered_the_page():
    assert mh.offered('stern') and all(mh.offered(k) for k in maker_machines.DETECT)
    assert set(maker_health.LOGS) == set(maker_machines.DETECT)
    assert not mh.offered('pedretti') and not mh.offered('')


class Channel:
    def __init__(self, script):
        self.script, self.sent = script, [b'@t m\n@up 5\n@e\n']

    def settimeout(self, t): pass
    def shutdown_write(self): pass
    def close(self): pass
    def recv(self, n): return self.sent.pop(0) if self.sent else b''


class Machine:
    def __init__(self, kind):
        self._care_kind, self.t, self.opened, self.ran = kind, self, [], []

    def open_session(self):
        c = Channel('')
        c.exec_command = lambda text: self.opened.append(text)
        return c

    def sh(self, script, timeout=0, check=True):
        self.ran.append(script)
        return 'queen\n'

    def close(self): pass


def test_one_stream_and_nothing_to_stop_on_the_machine():
    m = Machine('pb')
    s = mh.HealthState()
    src = mh.RemoteSource('x', s, connect=lambda a: m)
    asked = len(m.ran)
    src.start()
    for th in src._threads:
        th.join(5)
    assert len(m.opened) == 1 and m.opened[0].startswith('/bin/sh -c ') and len(m.opened[0]) < 8000
    assert s.snapshot()['state'] == 'ended' and s.snapshot()['title'] == 'Queen'
    src.stop()
    assert len(m.ran) == asked                       # no stop command: the loop leaves nothing behind


def test_the_script_only_reads():
    for kind in maker_health.LOGS:
        text = maker_health.script(kind)
        assert not re.search(r'\b(rm|mkfifo|mknod|touch|tee|kill|mv|cp)\b', text)
        assert not re.search(r'(?<![0-9&])>(?!&|/dev/null)', re.sub(r'\d?>\s*/dev/null|\d>&\d|2>/dev/null', '', text))


SHELLS = [x for x in (['dash'], ['bash', '--posix'], ['busybox', 'sh']) if shutil.which(x[0])]


@pytest.mark.skipif(sys.platform != 'linux', reason='needs a POSIX shell and /proc')
@pytest.mark.parametrize('shell', SHELLS, ids=lambda x: x[0])
def test_the_script_follows_files_that_grow_rotate_and_are_emptied(tmp_path, shell):
    d = tmp_path / 'pad vm'                          # a folder with a blank, as Godot's
    (d / 'modes').mkdir(parents=True)
    trace, health, log = d / 'pad_input_trace', d / 'pad_health.log', d / 'padvm.log'
    now = int(time.time())

    def start_at(n, ms):
        return '[trace] %d ms game %d start at %d - queen 2.1G, switches 0..80, pb arm\n[swstate] %d ms closed \n' % (
            ms, n, int(time.time()), ms)
    trace.write_text('[trace] 1 ms game 1 start at %d - queen 2.1G, switches 0..80, pb arm\n[sw] 5 ms +5h\n' % now
                     + start_at(2, 1000) + '[sw] 1001 ms +0h\n')
    health.write_text('[health] %s x pid %d, up 5 s, a\n[sw] 0 on 9 off 9 last 10 ms\n'
                      % (time.strftime('%Y-%m-%d %H:%M:%S'), os.getpid()))
    log.write_text(''.join('line %d\n' % i for i in range(60)))
    script = maker_health.script('pb', count=200, every=0.1)
    script = script.replace(maker_health.trace_history.PLACES['pb'], 'T="%s"; M="%s"' % (trace, d / 'modes'))
    p = subprocess.Popen(shell + ['-c', script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    s = mh.HealthState()
    s.follow_maker('pb', 'queen')
    th = threading.Thread(target=lambda: [s.lines(b.decode()) for b in iter(lambda: p.stdout.read1(65536), b'')], daemon=True)
    th.start()

    def until(what, secs=15):
        end = time.time() + secs
        while time.time() < end:
            snap = s.snapshot()
            if what(snap):
                return snap
            time.sleep(0.05)
        raise AssertionError(repr([snap['events'][-5:], snap['log'][-3:], snap['title'], snap['has']]))

    def hits(snap):
        return names(snap['switches']).get('Right Ramp Made', {}).get('hits')
    try:
        snap = until(lambda x: x['log'] and x['counts_game'] and hits(x) == 1)
        assert [e['what'] for e in snap['events']] == ['game start', 'closed']         # the last game, not the first
        assert [x['text'] for x in snap['log']] == ['line %d' % i for i in range(20, 60)]
        with open(trace, 'a') as f:
            f.write('[sw] 1100 ms -0h\n[sw] 1200 ms +')
            f.flush()
            time.sleep(0.4)
            f.write('0h\n')
        with open(log, 'a') as f:
            f.write('one more\n')
        snap = until(lambda x: hits(x) == 2 and x['log'][-1]['text'] == 'one more')
        assert len(snap['log']) == 41
        os.rename(trace, str(trace) + '.1')          # as the runtime does past 4 MB
        trace.write_text(start_at(3, 5000) + '[sw] 5100 ms +0h\n')
        until(lambda x: hits(x) == 1)
        trace.write_text('')                         # "Delete the recorded games"
        time.sleep(1.2)
        with open(trace, 'a') as f:
            f.write(start_at(4, 9000) + '[sw] 9100 ms +0h\n[sw] 9200 ms -0h\n[sw] 9300 ms +0h\n')
        snap = until(lambda x: hits(x) == 2)
        assert snap['has']['running'] is True and snap['series']['mem']
        health.write_text(health.read_text().replace('pid %d' % os.getpid(), 'pid 99999999'))
        until(lambda x: x['has']['running'] is False)
        assert sorted(x.name for x in d.iterdir()) == ['modes', 'pad_health.log', 'pad_input_trace', 'pad_input_trace.1',
                                                       'padvm.log']
    finally:
        p.kill()
    assert p.stderr.read() == b''


@pytest.mark.skipif(sys.platform != 'linux', reason='needs a POSIX shell and /proc')
def test_the_script_ends_when_the_page_goes(tmp_path):
    p = subprocess.Popen(['sh', '-c', maker_health.script('cgc', count=500, every=0.05)], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)
    p.stdout.readline()
    p.stdout.close()
    assert p.wait(10) is not None


def _js(name):
    with open(os.path.join(ROOT, 'pinball_decryptor', 'webui', 'static', 'js', *name.split('/')), encoding='utf-8') as f:
        return f.read()


def test_the_pages_offer_it_for_the_same_makers():
    shell = _js('shell.js')
    listed = set(re.findall(r'"(\w+)"', re.search(r'MACH_TRACE_MAKERS = \[(.*?)\]', shell).group(1)))
    health = re.search(r'MACH_HEALTH_MAKERS = \[(.*?)\]', shell).group(1)
    assert 'MACH_TRACE_MAKERS' in health
    assert listed | set(re.findall(r'"(\w+)"', health)) == {'stern'} | set(maker_machines.DETECT)
    assert 'n.health_offered' in _js('tabs/network.js')
