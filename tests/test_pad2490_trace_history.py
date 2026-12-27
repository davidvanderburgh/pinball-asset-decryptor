"""PAD-2490: a Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American or Dutch Pinball machine writes its
games in an input trace; the app collects them as game history and Play statistics counts them.  The scripts that run
on the machine run here for real, in a shell whose machine folders are under a temporary one."""
import os
import re
import shutil
import subprocess
import sys
import time
import types
import zipfile

import pytest

from pinball_decryptor.core import (game_timeline as G, machine_backups as B, machine_care as C, machine_history as H,
                                    play_stats as P, report_machine as R, trace_history as TH, trace_record as TR)

T0 = int(time.time()) - 7200
HK = ('ssh-ed25519', 'AAAAC3NzaC1lZDI1NTE5AAAAIHostKeyOfPad2490')
BASH = (r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")) or ""
pytestmark = pytest.mark.skipif(not os.path.isfile(BASH), reason="needs bash")

BOF = 'home/pinball/.local/share/godot/app_userdata/Dune/pad'
#: maker: title, version, the runtime's tag on the start line, the trace, the folder whose no_input_trace turns it off
MAKERS = {
    'jjp': ('Godfather', '?', '', 'jjpe/temp/pad_input_trace.log', 'jjpe/gen1/padmodes/modes'),
    'spooky': ('scooby_doo', '1.0', ', spooky godot', 'game/logs/pad_input_trace', 'game/code/pad/modes'),
    'ap': ('hot_wheels', '21.10.24', ', ap proc', 'game/logs/pad_input_trace', 'game/code/pad/modes'),
    'dp': ('big_lebowski', '1.15', ', dp proc', 'home/dp/game/logs/pad_input_trace', 'home/dp/game/1.15/pad/modes'),
    'bof': ('dune', '2026.11.10', ', bof godot', BOF + '/pad_input_trace', BOF + '/modes'),
    'pb': ('queen', '2.1G', ', pb io', 'game/queen/pad/vm/pad_input_trace', 'game/queen/pad/vm'),
}
JJP_MAP = '[swmap] %d ms 0=0.1.not used,9=1.2.LEFT LANE,20=2.16.Ramp Enter,21=2.32.Ramp Made,97=12.2.Trough 1\n'


def a_game(kind, n, at, ms=100000, scores=(1200, 900), over=True, lead=2, title='', version='', length=60000,
           shots=((20, 21),)):
    """One game as a runtime writes it: the attract edges before it, the start, two balls, its end."""
    name, ver, tag = MAKERS[kind][:3]
    out = ''.join('[sw] %d ms %s97\n' % (ms - 900 + 100 * i, '-+'[i % 2]) for i in range(lead))
    out += '[trace] %d ms game %d start at %d - %s %s, switches 0..296%s\n' % (
        ms, n, at, title or name, version or ver, tag)
    if kind == 'jjp':
        out += JJP_MAP % ms
    out += '[swstate] %d ms closed 97\n' % ms
    t = ms + 3000
    for group in shots:
        for sw in group:
            out += '[sw] %d ms +%d\n[sw] %d ms -%d\n' % (t, sw, t + 40, sw)
            t += 500
        t += 4000
    s = ' '.join(str(v) for v in (list(scores) + [0] * 4)[:4])
    for p in range(1, len(scores) + 1):
        out += '[trace] %d ms ball_end 1 player %d scores %s\n' % (ms + length - 5000 + p * 1000, p, s)
    if over:
        out += '[trace] %d ms game %d over scores %s\n' % (ms + length, n, s)
    return out


#: the machines run Linux; a Mac's own sed takes the word after -i as a backup suffix
MAC_SED = ('sed() { if [ "$1" = -i ]; then shift; command sed -i "" "$@"; else command sed "$@"; fi; }; '
           if sys.platform == 'darwin' else '')


class Shell:
    """A machine of maker *kind* whose folders are under *root*: every script runs in a real shell."""

    def __init__(self, root, kind):
        self.root, self._care_kind = str(root), kind
        self.host, self.port, self.identity, self.closed, self.ran = '192.168.4.90', 22, HK, 0, []
        w = self.root.replace('\\', '/')
        self.at = '/' + w[0].lower() + w[2:] if w[1:2] == ':' else w
        self.trace, self.modes = (os.path.join(self.root, *p.split('/')) for p in MAKERS[kind][3:5])
        for d in (os.path.dirname(self.trace), self.modes):
            os.makedirs(d, exist_ok=True)
        if kind == 'jjp':
            self.put(os.path.join(self.modes, 'title.cfg'), 'title = Godfather')       # no newline at its end
        if kind == 'pb':
            os.makedirs(os.path.join(self.root, 'etc', 'init.d'))
            self.put(os.path.join(self.root, 'etc', 'init.d', 'S02pinprog'), 'gamedir=/game/queen\n')

    @staticmethod
    def put(path, text, mode='w'):
        with open(path, mode, newline='\n', encoding='utf-8') as f:
            f.write(text)

    def add(self, *games):
        self.put(self.trace, ''.join(games), 'a')

    def _run(self, script):
        self.ran.append(script)
        # a path the machine gave back is under the root already (/tmp/... on Linux)
        script = re.sub(r'(?<![\w.}*"/-])(?!' + re.escape(self.at) + r')/(?=(?:jjpe|game|home|etc|var|root|tmp|dump|mnt|proc)\b)', self.at + '/', script)
        env = dict(os.environ, MSYS_NO_PATHCONV='1')
        return subprocess.run([BASH, '-c', MAC_SED + script.replace('G=/game', 'G=' + self.at + '/game')], capture_output=True,
                              env=env, timeout=60)

    def sh(self, script, timeout=60, check=True):
        r = self._run(script)
        return r.returncode, r.stdout.decode('utf-8', 'replace')

    def raw(self, command):
        return self._run(command).stdout

    def close(self):
        self.closed += 1


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(H, 'root', lambda: str(tmp_path / 'pc'))
    monkeypatch.setattr(H.config, 'app_data_dir', lambda: str(tmp_path / 'app'), raising=False)
    return tmp_path


@pytest.fixture(params=sorted(MAKERS))
def machine(request, store):
    m = Shell(store / 'machine', request.param)
    if request.param == 'pb':               # its folder is read from a file on the machine: said where it is here
        m.put(os.path.join(m.root, 'etc', 'init.d', 'S02pinprog'), 'gamedir=%s/game/queen\n' % m.at)
    return m


def collect(m, **kw):
    return H.collect(m, 'mid', 200, **kw)


def games(mid='mid'):
    return sorted((e for e in H.kept(mid) if e['what'] == 'game'), key=lambda e: e['name'])


def test_every_makers_games_come_over_and_only_the_new_ones_the_next_time(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0), a_game(kind, 2, T0 + 100, ms=200000, scores=(5000,)))
    res = collect(machine)
    assert res['look']['recorder'] and not res['look']['off'] and len(res['new']) == 2
    got = games()
    assert [e['scores'] for e in got] == [[1200, 900], [5000]]
    assert [e['players'] for e in got] == [2, 1] and all(e['finished'] for e in got)
    assert [int(e['seconds']) for e in got] == [60, 60]
    assert H.state('mid')['maker'] == kind
    before = {e['name'] for e in got}
    assert collect(machine)['new'] == []
    machine.add(a_game(kind, 3, T0 + 300, ms=300000))
    assert len(collect(machine)['new']) == 1 and before < {e['name'] for e in games()}


def test_a_game_being_played_is_on_now_then_whole(machine):
    kind = machine._care_kind
    whole = a_game(kind, 1, T0)
    cut = whole.index('[trace] ', whole.index('start at'))
    machine.add(whole[:cut])
    collect(machine)
    assert [e['ending'] for e in games()] == ['part']
    machine.add(whole[cut:])
    collect(machine)
    got = games()
    assert len(got) == 1 and got[0]['ending'] == 'rec' and got[0]['finished']


def test_the_statistics_count_the_games_with_the_names_they_bring(store):
    m = Shell(store / 'machine', 'jjp')
    m.add(a_game('jjp', 1, T0, shots=((20, 21), (20, 21), (9,))), a_game('jjp', 2, T0 + 100, ms=200000))
    collect(m)
    page = P.page_state('mid')
    assert page['title_names'][page['title']] == 'The Godfather' and page['games'] == 2 and page['named']
    assert {h['name'].lower(): h['n'] for h in page['hits']}['left lane'] == 1
    ramp = next(s for s in page['shots'] if 'ramp' in s['name'].lower())
    assert ramp['made'] == 3 and page['best'] == 1200
    assert P.page_state('mid') == page                              # from what the first count kept


def test_a_launch_button_and_the_jet_bumpers_are_no_shots():
    from pinball_decryptor.core import play_stats, trace_record
    assert trace_record.playfield_names({1: "Launch Ball", 2: "Launch Button", 3: "Launch Ramp"}) == {3: "Launch Ramp"}
    shot = [n for n in ("Left Jet", "Jets", "Jet Fighter", "Jet Target") if play_stats.is_shot(play_stats.FIRST_BOARD, n)]
    assert shot == ["Jet Fighter", "Jet Target"]


def test_a_collected_game_opens_as_a_timeline_with_its_own_names(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0, shots=((20,), (290,))))
    collect(machine)
    b = G.from_history('mid', games()[0]['name'], H.folder('mid'))
    key = G.games(b)[0]['key']
    names = G.names_of(b, key)
    tl = G.build(b, key, names)
    assert names['own'] and names['switch'][TR.place(20)]
    said = ' '.join(str(e) for e in tl['events'])
    assert names['switch'][TR.place(20)] in said and 'Switch 290' in said and ' bit ' not in said
    never = tl['summary']['never_hit']
    assert never and len(never) < tl['summary']['switches'] <= len(names['switch']) + 1
    assert not any(n.startswith('Switch ') for n in never)


def test_a_renumbered_switch_is_the_same_one_by_its_name(store):
    m = Shell(store / 'machine', 'jjp')
    old = a_game('jjp', 1, T0, shots=((9,),))
    new = a_game('jjp', 2, T0 + 100, ms=200000, shots=((30,),)).replace(',9=1.2.LEFT LANE', ',30=3.64.LEFT LANE')
    m.add(old, new)
    collect(m)
    lanes = [h for h in P.page_state('mid')['hits'] if h['name'] .lower() == 'left lane']
    assert [h['n'] for h in lanes] == [2]


def test_every_maker_is_counted(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0, shots=((9,), (12,), (15,), (20,), (21,), (2,), (3,), (33,), (40,))))
    collect(machine)
    page = P.page_state('mid')
    assert page['games'] == 1 and page['hits'] and page['title_names'][page['title']]
    assert not any('board' in h['name'].lower() or ' bit ' in h['name'] for h in page['hits'])
    assert P.offered(types.SimpleNamespace(key=kind, current_era=''))
    assert not P.offered(types.SimpleNamespace(key='cgc', current_era=''))


def test_the_trace_moving_aside_loses_and_doubles_nothing(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0), a_game(kind, 2, T0 + 100, ms=200000))
    collect(machine)
    machine.add(a_game(kind, 3, T0 + 200, ms=300000))
    os.replace(machine.trace, machine.trace + '.1')
    machine.add(a_game(kind, 4, T0 + 300, ms=400000))
    assert len(collect(machine)['new']) == 2 and len(games()) == 4
    assert collect(machine)['new'] == []


def test_the_lead_written_after_the_start_is_part_of_the_game():
    from pinball_decryptor.core import machine_replay as MR
    head = "[trace] 30000 ms game 1 start at 1796176000 - looney 1.0, switches 1..80, spooky godot\n"
    (g,) = MR.games_in(head + "[sw] 16000 ms +5\n[sw] 29000 ms -5\n[sw] 31000 ms +6\n"
                       "[trace] 40000 ms game 1 over scores 7 0 0 0\n")
    assert g.complete and g.scores[0] == 7 and len([ln for ln in g.lines if ln.startswith("[sw]")]) == 3
    cut = MR.games_in(head + "[sw] 16000 ms +5\n[sw] 31000 ms +6\n[sw] 12000 ms +5\n"
                      + head.replace("30000", "13000").replace("6000 -", "6900 -"))
    assert [x.complete for x in cut] == [False, False] and cut[0].end_ms == 31000


def test_a_power_cut_ends_the_game_where_it_stopped(machine):
    """The next start's edges are not the cut game's."""
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0, ms=500000, over=False), a_game(kind, 2, T0 + 900, ms=100000, lead=40))
    collect(machine)
    first, second = games()
    assert first['ending'] == 'cut' and first['seconds'] <= 60 and second['finished']


def test_an_old_unfinished_game_is_not_on_now(machine):
    machine.add(a_game(machine._care_kind, 1, T0, over=False))
    os.utime(machine.trace, (T0 + 60, T0 + 60))
    collect(machine)
    assert [e['ending'] for e in games()] == ['cut']


def test_a_machine_whose_clock_never_ran_keeps_every_game(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, 30, scores=(1,)))
    collect(machine)
    machine.add(a_game(kind, 1, 30, ms=100001, scores=(2,)))
    collect(machine)
    assert sorted(e['scores'][0] for e in games()) == [1, 2]


def test_recording_turns_off_and_on(machine):
    machine.add(a_game(machine._care_kind, 1, T0))
    H.set_recording(machine, False, 'mid')
    assert H.look(machine)['off'] and H.state('mid')['recording'] is False
    H.set_recording(machine, False, 'mid')
    if machine._care_kind == 'jjp':
        with open(os.path.join(machine.modes, 'title.cfg')) as f:
            assert f.read() == 'title = Godfather\ninput_trace = 0\n'
    else:
        assert os.path.exists(os.path.join(machine.modes, 'no_input_trace'))
    H.set_recording(machine, True, 'mid')
    assert not H.look(machine)['off'] and collect(machine)['new']


def test_wiping_empties_both_and_the_next_game_is_kept(machine):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0), a_game(kind, 2, T0 + 100, ms=200000))
    shutil.copy(machine.trace, machine.trace + '.1')
    collect(machine)
    on_machine, on_pc = H.wipe(machine, 'mid')
    assert on_machine and on_pc == 2 and not games()
    assert os.path.getsize(machine.trace) == 0 and not os.path.exists(machine.trace + '.1')
    assert collect(machine)['new'] == []
    machine.add(a_game(kind, 3, T0 + 300, ms=300000))
    assert len(collect(machine)['new']) == 1


def test_a_machine_without_pads_modes_says_so(store):
    m = Shell(store / 'machine', 'spooky')
    shutil.rmtree(os.path.join(m.root, 'game'))
    res = collect(m)
    assert not res['look']['recorder'] and res['new'] == []
    assert "PAD's modes" in H.no_recorder(m)


def test_saved_logs_and_a_report_carry_the_games(machine, store):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0), a_game(kind, 2, T0 + 100, ms=200000))
    dest = str(store / 'logs.zip')
    C.grab_logs(machine, dest, history='last')
    with zipfile.ZipFile(dest) as z:
        held = [n for n in z.namelist() if n.startswith('dump/pad_history/')]
        assert len(held) == 1 and TR.maker_of(H.flight_record.parse(z.read(held[0]))[0]) == kind
        assert any('pad_input_trace' in n for n in z.namelist()) or kind == 'jjp'
    assert len(R.gather(machine)['history']) == 2


def test_the_background_pass_takes_a_linked_machine_by_its_address(machine, monkeypatch):
    kind = machine._care_kind
    machine.add(a_game(kind, 1, T0))
    monkeypatch.setattr(B, 'known', lambda: [{'address': machine.host, 'host_key': HK, 'game': 'what it says',
                                              'id': 'mid'}])
    assert H.auto_pass(set(), 200, connect=lambda a: machine) == []
    (_, res, err), = H.auto_pass(set(), 200, connect=lambda a: machine, addresses={machine.host})
    assert not err and len(res['new']) == 1 and machine.closed == 1
    machine._care_kind = 'cgc'
    assert H.auto_pass(set(), 200, connect=lambda a: machine, addresses={machine.host})[0][2] == 'no game recorder'


def test_the_attract_edges_before_a_game_are_capped():
    text = ''.join('[sw] %d ms %s5\n' % (i * 1000, '+-'[i % 2]) for i in range(1, 100)) \
        + a_game('jjp', 1, T0, ms=100000)
    (_, data), = TR.split(text.encode())[0]
    first = min(e.ms for s in H.flight_record.parse(data) for e in s.events
                if e.kind == H.flight_record.SWITCH)
    assert TR.split(text.encode())[1] == len(text) and first >= 0


@pytest.mark.parametrize('n', [0, 63, 64, 296, 3583, 3584])
def test_a_switch_has_one_place(n):
    node, bit = TR.place(n)
    assert 8 <= node < 64 and 0 <= bit < 64
    if n < TR.PLACES:
        assert TR.label_of(node, bit) == 'Switch %d' % n


def test_every_maker_with_a_trace_is_one_the_app_can_tell(monkeypatch):
    assert set(TH.PLACES) == set(MAKERS) and set(MAKERS) <= set(C.maker_machines.DETECT)
    assert not TH.has('cgc') and not TH.has('stern')
