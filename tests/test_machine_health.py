"""PAD-1791: the Machine health page's live feed (core/machine_health.py)."""
import struct

from pinball_decryptor.core import flight_record as fr
from pinball_decryptor.core import machine_health as mh

R = struct.Struct('<IBBHII')


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return R.pack(ms, kind, node, rid, a, b)


def text(tag, s, kind=fr.TEXT):
    out = b''
    raw = s.encode()
    for i in range(0, len(raw), 8):
        part = raw[i:i + 8].ljust(8, b'\0')
        a, b = struct.unpack('<II', part)
        out += rec(0, kind, ord(tag), i // 8, a, b)
    return out


def hello(ms=1000):
    return (rec(0, fr.SESSION, 1, 16, fr.MAGIC, 1700000000) + text('E', '/games/godzilla_le/game')
            + rec(ms, mh.LIVE, 0, 1, 0, 0))


NAMES = {'switch': {(8, 7): 'LEFT FLIPPER', (8, 20): 'START BUTTON'}, 'coil': {(9, 3): 'LEFT SLING'}}


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def state(clock=None):
    return mh.HealthState(names_for=lambda title: NAMES if title == 'godzilla_le' else {}, clock=clock or Clock())


def test_decoder_takes_records_in_any_pieces():
    data = hello() + rec(1100, fr.SWITCH, 8, 7, 0)
    d = mh.Decoder()
    got = []
    for i in range(0, len(data), 5):
        got += d.feed(data[i:i + 5])
    assert [e.kind for e in got] == [fr.SESSION, mh.LIVE, fr.SWITCH]
    assert d.title == 'godzilla_le'
    assert d.buf == b''


def test_a_switch_press_shows_with_its_name_and_counts():
    c = Clock(1000.0)
    s = state(c)
    s.records(hello(5000))
    c.t = 1001.0
    s.records(rec(6000, fr.SWITCH, 8, 7, 0))          # closed (active low)
    snap = s.snapshot()
    assert snap['title'] == 'godzilla_le' and snap['state'] == 'live'
    sw = {(x['node'], x['bit']): x for x in snap['switches']}
    assert sw[(8, 7)]['name'] == 'LEFT FLIPPER' and sw[(8, 7)]['closed'] is True and sw[(8, 7)]['hits'] == 1
    ev = snap['events'][-1]
    assert ev['k'] == 'switch' and ev['name'] == 'LEFT FLIPPER' and ev['what'] == 'closed'
    # on this computer's clock: the hello came at 1000.0 with ms 5000, so ms 6000 is 1001.0
    assert abs(ev['t'] - 1001.0) < 1e-6
    s.records(rec(6100, fr.SWITCH, 8, 7, 1))
    sw = {(x['node'], x['bit']): x for x in s.snapshot()['switches']}
    assert sw[(8, 7)]['closed'] is False and sw[(8, 7)]['hits'] == 1   # an opening is not a hit


def test_hello_counts_then_coil_fires_and_game_start_resets():
    s = state()
    s.records(hello() + rec(1000, mh.SWCOUNT, 8, 20, 3 | 4 << 16, 900) + rec(1000, mh.COILCOUNT, 9, 3, 7, 950)
              + rec(1000, mh.BOARD, 9, 0, 1 | 4, 2))
    snap = s.snapshot()
    sw = {(x['node'], x['bit']): x for x in snap['switches']}
    co = {(x['node'], x['idx']): x for x in snap['coils']}
    assert sw[(8, 20)]['hits'] == 3 and co[(9, 3)]['fires'] == 7 and co[(9, 3)]['name'] == 'LEFT SLING'
    assert snap['boards'] == [{'node': 9, 'answering': True, 'failing': False, 'faults': 2}]
    s.records(rec(1200, fr.COIL, 9, 3, 1))
    assert {(x['node'], x['idx']): x for x in s.snapshot()['coils']}[(9, 3)]['fires'] == 8
    s.records(rec(1300, fr.COIL, 9, 3, 3))                               # an off is not a fire
    assert {(x['node'], x['idx']): x for x in s.snapshot()['coils']}[(9, 3)]['fires'] == 8
    s.records(rec(1400, fr.MARK, fr.MARK_GAME_START))
    snap = s.snapshot()
    assert all(x['hits'] == 0 for x in snap['switches']) and all(x['fires'] == 0 for x in snap['coils'])
    assert snap['counts_game'] is True and snap['events'][-1]['what'] == 'game start'


def test_a_mode_mark_carries_its_name_and_faults_count():
    s = state()
    s.records(hello() + text('M', 'KAIJU RUSH') + rec(1500, fr.MARK, 8, 0))
    assert s.snapshot()['events'][-1] == {'n': 1, 't': s.snapshot()['events'][-1]['t'], 'k': 'mark', 'name': 'KAIJU RUSH',
                                          'what': 'mode start'}
    s.records(rec(1600, fr.FAULT, 10, 0x80, 1, 0) + rec(1700, fr.FAULTS, 10, 1, 4))
    b = s.snapshot()['boards']
    assert b == [{'node': 10, 'answering': False, 'failing': True, 'faults': 5}]
    s.records(rec(1800, fr.FAULT, 10, 0x80, 6, 0))
    assert s.snapshot()['boards'][0]['answering'] is True


def test_a_new_session_starts_afresh():
    s = state()
    s.records(hello() + rec(1100, fr.SWITCH, 8, 7, 0))
    s.records(hello(50))
    snap = s.snapshot()
    assert snap['events'] == [] and all(x['hits'] == 0 for x in snap['switches'])


SAMPLE = '''@t m
@up 100.5 90
@cpu 100 0 100 800 0 0 0 0 0 0
@mem MemTotal: 1000000
@mem MemAvailable: 600000
@temp 51000
@load 0.42
@h s 1700000000 up=100 load=42 cpu=300 game=200 tick=1500/4000/600 late=0
@h m 1700000000 calls=600 us=20000 max=400 over=0 refused=0 logs=0 heap=0 name=KAIJU RUSH
@log
   12345 [KAIJU RUSH] started
   12400 [pad] a line

@end
@e
'''


def test_numbers_and_mode_log():
    c = Clock(2000.0)
    s = state(c)
    s.lines(SAMPLE)
    c.t = 2002.0
    s.lines(SAMPLE.replace('@cpu 100 0 100 800', '@cpu 150 0 150 900')[:40])      # in pieces
    s.lines(SAMPLE.replace('@cpu 100 0 100 800', '@cpu 150 0 150 900')[40:].replace('@log', '@nolog'))
    snap = s.snapshot()
    assert snap['series']['cpu'][-1][1] == 50.0          # 100 busy of 200
    assert snap['series']['mem'][-1][1] == 40.0
    assert snap['series']['temp'][-1][1] == 51.0
    assert snap['series']['tick'][-1][1] == 1.5
    assert snap['modes'][0]['name'] == 'KAIJU RUSH' and snap['modes'][0]['pct'] == 0.2
    assert snap['has_runtime'] is True
    assert [l['text'] for l in snap['log']] == ['[KAIJU RUSH] started', '[pad] a line']
    # the freshest line anchors the clock: the last one came at 2000.0, the first 55 ms before it
    assert abs(snap['log'][1]['t'] - 2000.0) < 1e-6 and abs(snap['log'][0]['t'] - 1999.945) < 1e-6


def test_charts_keep_ten_minutes():
    c = Clock(0.0)
    s = state(c)
    for i in range(400):
        c.t = i * 2.0
        s.lines(SAMPLE.replace('@log', '@nolog'))
    pts = s.snapshot()['series']['mem']
    assert pts[0][0] >= c.t - mh.WINDOW and len(pts) <= mh.WINDOW // 2 + 1


def test_scripts_fill_in():
    rec_s, smp, stop = mh.machine_scripts()
    assert '/run/pad-rec.live' in rec_s and 'mkfifo' in rec_s and '{' not in rec_s.replace('{ ', '')
    assert 'pad-health.now' in smp and '/dump/mode.log' in smp
    assert stop.startswith('if read a b < /run/pad-health.pid')
    rec_s, smp, stop = mh.rig_scripts(3, 4242)
    assert 'F=/proc/4242/root/run/pad-rec.live' in rec_s and '/tmp/pad-health-3.pid' in rec_s
    assert '[ "${s:-0}" = "3" ]' in smp and 'R=/proc/$G/root' in smp



def test_spike3_rig_scripts_find_the_game_under_the_runs_record():
    """PAD-2147: a Spike 3 rig's game is found under the pid its run record names (read again at each look), and
    its mode log is read through /connectivity/dump, as /dump is a link to it."""
    rec_s, smp, stop = mh.rig_scripts(2, 0, 'spike3', '/mnt/c/Users/x/.pad-rig/spike3-2.run', 777)
    assert "'/mnt/c/Users/x/.pad-rig/spike3-2.run'" in smp and 't=${t:-777}' in smp
    assert 'PPid' in smp and 'hwshim' not in smp and 'PAD_SLOT' not in smp
    assert 'M=$R/connectivity/dump/mode.log' in smp and '/tmp/pad-health-s3-2.pid' in stop
    rec_s, smp, stop = mh.rig_scripts(2, 0, 'spike3', "/x/'; rm -rf /; '", 1)
    assert "rm -rf /;" not in smp                    # the record's path can't break out of its quotes
    _, smp2, _ = mh.rig_scripts(2, 0)
    assert 'M=$R/dump/mode.log' in smp2 and 'hwshim' in smp2


def test_rig_runs_has_the_spike3_rigs(tmp_path, monkeypatch):
    import json
    import os
    import time
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(rigslot, 'board_dir', lambda: str(tmp_path))
    monkeypatch.setattr(rigslot, 'board', lambda now=None: [])
    rec = {"emu": "spike3", "slot": 4, "game": "fallout_le", "distro": "Ubuntu", "pid": 4321,
           "root": "/var/tmp/pad-s3/slot4"}
    (tmp_path / 'spike3-4.run').write_text(json.dumps(rec) + '\n')
    old = dict(rec, slot=5, pid=99)
    (tmp_path / 'spike3-5.run').write_text(json.dumps(old) + '\n')
    t = time.time() - rigslot.RUN_FRESH_S - 30                 # a run that has gone: its beater stopped
    os.utime(tmp_path / 'spike3-5.run', (t, t))
    runs = mh.rig_runs()
    assert [(r['slot'], r['emu'], r['pid'], r['game']) for r in runs] == [(4, 'spike3', 4321, 'fallout_le')]
    assert runs[0]['record'].endswith('/spike3-4.run') and runs[0]['root'] == '/var/tmp/pad-s3/slot4'
    assert mh._wsl_path('C:\\Users\\x\\.pad-rig\\spike3-4.run') == '/mnt/c/Users/x/.pad-rig/spike3-4.run'


def test_scripts_run_in_a_shell(tmp_path):
    """The numbers' loop, run for real by a POSIX shell against this computer's /proc when there is one."""
    import shutil
    import subprocess
    sh = shutil.which('sh')
    import os
    if not sh or not os.path.exists('/proc/stat'):
        import pytest
        pytest.skip('needs a POSIX shell and /proc')
    script = mh.SAMPLE_SCRIPT.format(find_def='', find='G=m', count=1, every=0, mlog=mh.MODE_LOG)
    out = subprocess.run([sh, '-c', script], capture_output=True, text=True, timeout=20).stdout
    s = state()
    s.lines(out)
    assert s.snapshot()['series']['mem']


def test_the_network_tab_opens_follows_and_closes_the_page(tmp_path, monkeypatch):
    """The page follows the picked machine, shows what it streams, and closing it (or leaving the tab) stops it."""
    import time
    from tests.test_machine_screen import _ready
    from tests.webui_harness import web_app
    made = []

    class Fake:
        def __init__(self, address, state, log=None, connect=None):
            self.address, self.state, self.stopped = address, state, False
            made.append(self)

        def start(self):
            self.state.records(hello() + rec(1100, fr.SWITCH, 8, 7, 0))
            return self

        def stop(self):
            self.stopped = True

    monkeypatch.setattr(mh, 'RemoteSource', Fake)
    monkeypatch.setattr(mh, 'rig_runs', lambda: [])
    monkeypatch.setattr(mh, 'names_for_title', lambda title, runs=None: NAMES)

    def wait(w, done):
        for _ in range(300):
            w.drain()
            if done(w.state('network')):
                return
            time.sleep(0.02)
        raise AssertionError({k: v for k, v in w.state('network').items() if k.startswith('health')})

    with web_app(tmp_path, mfr='stern') as w:
        svc = _ready(w, tmp_path, monkeypatch)
        assert w.call('network.open_health')
        st = w.state('network')
        assert st['health_open'] and st['health_target'] == 'machine'
        assert [c['id'] for c in st['health_choices']] == ['machine']
        wait(w, lambda s: (s.get('health') or {}).get('events'))
        h = w.state('network')['health']
        assert made[0].address == '192.168.1.40' and h['state'] == 'live' and h['title'] == 'godzilla_le'
        assert h['events'][-1]['name'] == 'LEFT FLIPPER' and h['events'][-1]['what'] == 'closed'
        assert w.call('network.close_health')
        wait(w, lambda s: not s.get('health_open'))
        for _ in range(100):
            if made[0].stopped:
                break
            time.sleep(0.02)
        assert made[0].stopped
        assert w.call('network.open_health')
        wait(w, lambda s: len(made) > 1)                     # its reader starts on a thread
        w.run(svc.on_hide)                                   # leaving the tab stops it too
        wait(w, lambda s: not s.get('health_open'))
        for _ in range(100):
            if made[1].stopped:
                break
            time.sleep(0.02)
        assert made[1].stopped


def test_the_page_and_its_ways_in_are_there():
    from pathlib import Path
    web = Path(mh.__file__).parents[1] / 'webui'
    js = (web / 'static/js/tabs/machine_health.js').read_text(encoding='utf-8')
    assert 'network.close_health' in js and 'net-health-open' in js and 'title=""' not in js
    net = (web / 'static/js/tabs/network.js').read_text(encoding='utf-8')
    assert 'HealthCard' in net and 'MachineHealth' in net
    shell = (web / 'static/js/shell.js').read_text(encoding='utf-8')
    assert '"shellx.machines_go_" + page' in shell
    assert shell.count('goMachine("health", ') == 3 and 'mach-health-open' in shell
