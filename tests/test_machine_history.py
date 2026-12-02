"""PAD-1790: the machine keeps its own game history (/dump/pad_history, pad-rec.c) and the app collects it: what is
new or grew comes over, the PC keeps its own capped copy and an index, recording turns off and the history wipes,
and Grab logs takes a span of it."""
import io
import struct
import tarfile
import time
import zipfile

import pytest

from pinball_decryptor.core import flight_record as F, machine_backups as B, machine_care as C, machine_history as H

HK = ('ssh-ed25519', 'AAAAC3NzaC1lZDI1NTE5AAAAIHostKeyOfTheGameRoomVenom')
T0 = 1764590000                                     # 2025-12-01, the machine's clock


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return struct.pack('<IBBHII', ms, kind, node, rid, a, b)


def text(tag, s):
    raw = s.encode().ljust(8, b'\0')
    return rec(0, F.TEXT, ord(tag), 0, *struct.unpack('<II', raw[:8]))


def game_file(start, scores=(1000, 2500), length=180, crash=False, over=True, pad=0, cont=False):
    """One history file as pad-rec writes it: its session, the game's texts, a game of len(scores) players."""
    out = rec(0, F.SESSION_CONT if cont else F.SESSION, 1, 16, F.MAGIC, start) + text('G', 'v1.00')
    out += rec(4000, F.MARK, F.MARK_GAME_START)
    for p, v in enumerate(scores, 1):
        out += rec(9000 + p, F.SCORE, p, 0, v, 0) + rec(9000 + p, F.MARK, F.MARK_BALL_END, 1, p)
    out += b''.join(rec(10000 + i, F.SWITCH, 1, i % 32, 1) for i in range(pad))
    if crash:
        out += rec(4000 + length * 1000, F.MARK, 12)
    elif over:
        out += rec(4000 + length * 1000, F.MARK, F.MARK_GAME_OVER)
    return out


class Machine:
    """A machine whose /dump/pad_history is :attr:`files`."""

    def __init__(self, files=None, recorder=True, now=T0 + 3600):
        self.files, self.recorder, self.off, self.now, self.ran = dict(files or {}), recorder, False, now, []
        self.host, self.port, self.identity, self.closed = '192.168.4.80', 22, HK, 0

    def sh(self, script, timeout=60, check=True):
        self.ran.append(script)
        if script == H.LOOK:
            out = ['REC'] if self.recorder else []
            out += ['NOW %d' % self.now, 'DIR'] + (['OFF'] if self.off else [])
            out += ['history %s' % ('off' if self.off else 'recording')]
            out += ['%d %s' % (len(d), n) for n, d in sorted(self.files.items())]
            return 0, '\n'.join(out) + '\n'
        if script.endswith('touch %s/off' % H.REMOTE):
            self.off = True
        elif script == 'rm -f %s/off' % H.REMOTE:
            self.off = False
        elif script.startswith('cd %s 2>/dev/null && n=' % H.REMOTE):
            n = len(self.files)
            self.files.clear()
            return 0, '%d\n' % n
        elif script.startswith('readlink /games/game'):
            return 0, 'venom_le/game\n'
        return 0, ''

    def raw(self, command):
        self.ran.append(command)
        if command.startswith('cd %s && tar cf - ' % H.REMOTE):
            names = command.split('tar cf - ', 1)[1].split(' 2>')[0].split()
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode='w') as t:
                for n in names:
                    if n in self.files:
                        info = tarfile.TarInfo(n)
                        info.size = len(self.files[n])
                        t.addfile(info, io.BytesIO(self.files[n]))
            return buf.getvalue()
        if command.startswith('tail -c +'):
            off, path = command[len('tail -c +'):].split(' 2>')[0].split(' ', 1)
            return self.files.get(path.rsplit('/', 1)[1], b'')[int(off) - 1:]
        return b''

    def close(self):
        self.closed += 1


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(H, 'root', lambda: str(tmp_path / 'machine_history'))
    monkeypatch.setattr(B, 'known', lambda: [{'address': '192.168.4.80', 'host_key': HK, 'game': 'venom_le',
                                              'id': B.machine_id(HK, '192.168.4.80')}])
    return tmp_path


def name(start, n=0, ending='rec'):
    return '%d-%03d.%s' % (start, n, ending)


def test_a_history_file_reads_as_one_line_of_the_index():
    e = F.summary(game_file(T0, (1000, 2500, 30)), name(T0))
    assert e['what'] == 'game' and e['start'] == T0 + 4 and e['seconds'] == 180 and e['finished']
    assert e['players'] == 3 and e['scores'] == [1000, 2500, 30] and e['build'] == 'v1.00' and not e['crash']
    e = F.summary(game_file(T0, crash=True), name(T0, ending='crash'))
    assert e['crash'] and e['ending'] == 'crash'
    attract = rec(0, F.SESSION, 1, 16, F.MAGIC, T0) + rec(60000, F.SWITCH, 1, 3, 1)
    assert F.summary(attract, name(T0))['what'] == 'session'
    assert F.summary(b'junk' * 8, name(T0))['what'] == 'unreadable'


def test_a_game_cut_before_its_first_ball_ended_reads():
    # the rig, PAD-1790: the power pulled 22 s into a game, no ball over yet, no scores: the summary raised
    e = F.summary(game_file(T0, scores=(), over=False), name(T0, ending='cut'))
    assert e['what'] == 'game' and e['players'] == 1 and e['scores'] == [] and e['balls'] == 0
    assert not e['finished'] and e['ending'] == 'cut'


def test_one_file_the_reader_trips_on_never_stops_the_collect(store, monkeypatch):
    m = Machine({name(T0): game_file(T0), name(T0 + 600, 1): game_file(T0 + 600)})
    real = F.summary

    def trips(blob, n):
        if n == name(T0):
            raise ValueError('a reader bug')
        return real(blob, n)
    monkeypatch.setattr(F, 'summary', trips)
    res = H.collect(m, mid='m1')
    assert sorted(res['new']) == sorted(m.files)
    rows = {e['name']: e for e in H.kept('m1')}
    assert rows[name(T0)]['what'] == 'unreadable' and rows[name(T0 + 600, 1)]['what'] == 'game'


def test_the_new_games_come_over_and_nothing_twice(store):
    m = Machine({name(T0): game_file(T0), name(T0 + 600, 1, 'crash'): game_file(T0 + 600, crash=True),
                 name(T0 + 1200, 2, 'part'): game_file(T0 + 1200, over=False)})
    res = H.collect(m, cap_mb=64)
    assert sorted(res['new']) == sorted(m.files) and res['games'] == 2 and res['crashes'] == 1
    assert H.said(res, 'Venom') == 'Collected 2 new games from Venom (1 with a crash).'
    rows = H.kept(res['id'])
    assert [r['name'] for r in rows] == [name(T0 + 1200, 2, 'part'), name(T0 + 600, 1, 'crash'), name(T0)]
    assert res['id'] == B.machine_id(HK, '192.168.4.80') and any(C.FLIGHT_FLUSH == r for r in m.ran)
    again = H.collect(m, cap_mb=64)
    assert again['new'] == [] and H.said(again) == ''
    assert H.state(res['id'])['clock_shift'] != 0              # the machine's clock and this computer's


def test_the_game_being_played_is_fetched_from_where_the_copy_ends(store):
    part = name(T0, 0, 'part')
    m = Machine({part: game_file(T0, over=False)})
    mid = H.collect(m, cap_mb=64)['id']
    done = game_file(T0, over=False) + rec(200000, F.MARK, F.MARK_GAME_OVER)
    del m.files[part]
    m.files[name(T0)] = done                                   # the game ended: the file is done
    m.ran.clear()
    res = H.collect(m, cap_mb=64)
    assert res['new'] == [name(T0)] and res['games'] == 1
    tails = [r for r in m.ran if r.startswith('tail -c +')]
    assert tails and tails[0].startswith('tail -c +%d ' % (len(done) - 16 + 1))   # only the new bytes came
    assert [r['name'] for r in H.kept(mid)] == [name(T0)]
    with open(H.folder(mid) + '/' + name(T0), 'rb') as f:
        assert f.read() == done


def test_a_torn_record_of_the_game_in_play_waits_for_the_next_look(store):
    part = name(T0, 0, 'part')
    m = Machine({part: game_file(T0, over=False) + b'\x01\x02\x03'})
    mid = H.collect(m, cap_mb=64)['id']
    assert H.kept(mid)[0]['size'] % 16 == 0


def test_the_pc_keeps_games_the_machine_dropped(store):
    m = Machine({name(T0): game_file(T0), name(T0 + 600, 1): game_file(T0 + 600)})
    mid = H.collect(m, cap_mb=64)['id']
    del m.files[name(T0)]                                      # the machine's budget: its oldest game went
    m.files[name(T0 + 1200, 2)] = game_file(T0 + 1200)
    res = H.collect(m, cap_mb=64)
    assert res['new'] == [name(T0 + 1200, 2)] and len(H.kept(mid)) == 3


def test_over_the_pc_cap_the_oldest_go_and_crashes_last(store):
    big = 22000                                                # ~350 KB a game
    m = Machine({name(T0, 0, 'crash'): game_file(T0, crash=True, pad=big),
                 name(T0 + 600, 1): game_file(T0 + 600, pad=big), name(T0 + 1200, 2): game_file(T0 + 1200, pad=big),
                 name(T0 + 1800, 3): game_file(T0 + 1800, pad=big)})
    mid = H.id_of(m)
    H.CAP_MIN_MB, keep = 0, H.CAP_MIN_MB
    try:
        res = H.collect(m, cap_mb=1)
    finally:
        H.CAP_MIN_MB = keep
    names = sorted(r['name'] for r in H.kept(mid))
    assert res['pruned'] == 2 and names == [name(T0, 0, 'crash'), name(T0 + 1800, 3)]
    assert H.collect(m, cap_mb=1)['new'] == []                 # not fetched again while the machine holds them
    assert H.cap_of({}) == H.CAP_DEFAULT_MB and H.cap_of({H.CAP_KEY: 1}) == H.CAP_MIN_MB


def test_recording_off_and_on_and_the_wipe(store):
    m = Machine({name(T0): game_file(T0)})
    mid = H.collect(m, cap_mb=64)['id']
    H.set_recording(m, False)
    assert m.off and H.state(mid)['recording'] is False
    assert H.collect(m, cap_mb=64)['look']['off']
    H.set_recording(m, True)
    assert not m.off and H.state(mid)['recording'] is True
    assert H.wipe(m) == (1, 1)
    assert m.files == {} and H.kept(mid) == []
    m.files[name(T0)] = game_file(T0)                          # the same name again after a wipe comes over again
    assert H.collect(m, cap_mb=64)['new'] == [name(T0)]


def test_a_card_without_the_recorder_says_so(store):
    m = Machine(recorder=False)
    res = H.collect(m, cap_mb=64)
    assert not res['look']['recorder'] and res['new'] == []


def test_the_machines_of_my_machines_are_collected_by_themselves(store, monkeypatch):
    m = Machine({name(T0): game_file(T0)})
    monkeypatch.setattr(H, 'machine_kind', lambda machine: 'stern')
    said = []
    out = H.auto_pass({'venom_le'}, 64, connect=lambda a: m, log=lambda t, lvl: said.append(t))
    assert out[0][1]['games'] == 1 and m.closed == 1
    assert said == ['Collected 1 new game from venom_le at 192.168.4.80.']
    assert H.auto_pass({'godzilla_le'}, 64, connect=lambda a: m) == []        # not one of My machines
    assert H.auto_on({}) and not H.auto_on({H.AUTO_KEY: False})

    def away(address):
        raise OSError('no route to host')
    assert H.auto_pass({'venom_le'}, 64, connect=away)[0][2] == 'no route to host'


def test_grab_logs_takes_the_span_picked(store, tmp_path):
    files = {name(T0 - 10 * 86400): game_file(T0 - 10 * 86400), name(T0 - 3 * 86400, 1): game_file(T0 - 3 * 86400),
             name(T0, 2): game_file(T0), name(T0 + 600, 3, 'part'): game_file(T0 + 600, over=False)}
    now = T0 + 3600
    assert H.since(files, now, 'all') == sorted(files)
    assert H.since(files, now, 'week') == sorted(files)          # the game before the edge may run past it
    assert H.since(files, now, 'day') == sorted(files)[1:]
    assert H.since(files, now, 'last') == [name(T0, 2), name(T0 + 600, 3, 'part')]
    m = Machine(files, now=now)
    dest = tmp_path / 'logs.zip'
    C.grab_logs(m, str(dest), history='last')
    with zipfile.ZipFile(dest) as z:
        got = {n for n in z.namelist() if n.startswith('dump/pad_history/')}
        assert got == {'dump/pad_history/' + name(T0, 2), 'dump/pad_history/' + name(T0 + 600, 3, 'part')}
        assert b'dump/pad_history' in z.read('README.txt')
    C.grab_logs(m, str(dest), history='none')
    with zipfile.ZipFile(dest) as z:
        assert not any(n.startswith('dump/pad_history/') for n in z.namelist())


def test_machine_care_lists_the_games_held(store):
    from pinball_decryptor.webui.tabs import network as N
    view = N._history_view('192.168.4.80')
    assert view['rows'] == [] and 'no games' in view['summary']
    m = Machine({name(T0): game_file(T0, (12345670, 3200000)), name(T0 + 600, 1, 'crash'):
                 game_file(T0 + 600, crash=True), name(T0 + 1200, 2, 'cut'): game_file(T0 + 1200, over=False)})
    H.collect(m, cap_mb=64, now=T0 + 3600)                     # the machine's clock is right: no shift
    view = N._history_view('192.168.4.80')
    assert view['summary'].startswith('This computer holds 3 games from this machine') and '1 with a crash' in view['summary']
    cut, crash, game = view['rows']
    assert game[0] == time.strftime('%Y-%m-%d %H:%M', time.localtime(T0 + 4)) and game[1] == '3 min 0 s'
    assert game[2] == '2 players' and game[3] == '12,345,670  3,200,000' and game[4] == '' and not game[5]
    assert crash[4] == 'crashed' and crash[5] and cut[4] == 'the power went off'
    assert view['recording'] is True and view['collected'].startswith('Last collected')
