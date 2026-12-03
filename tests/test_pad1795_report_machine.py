"""PAD-1795: Report a problem can include the machine's logs (core/report_machine.py, the window in
webui/shellx_report.py)."""
import io
import json
import os
import random
import zipfile

import pytest

from pinball_decryptor.core import machine_care as C, machine_cloud, problem_report as P, report_machine as R
from tests import test_machine_history as TH
from tests.test_machine_history import store  # noqa: F401 - the PC's history folder, in tmp

H = TH.H
T0 = TH.T0


def _names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return sorted(z.namelist())


def _noise(n, seed=1):
    return random.Random(seed).randbytes(n)        # does not compress: sizes are what they say


def test_the_history_sent_is_the_newest_crash_then_the_newest_games():
    names = [TH.name(T0 + i * 600, i) for i in range(9)] + [TH.name(T0 + 120, 99, 'crash'),
                                                           TH.name(T0 + 9000, 7, 'part'), 'junk.txt']
    got = R.pick_history(names)
    assert got[0] == TH.name(T0 + 120, 99, 'crash')                 # the crash first, though older
    assert got[1] == TH.name(T0 + 9000, 7, 'part')                  # then the game being played
    assert got[2:] == [TH.name(T0 + i * 600, i) for i in (8, 7, 6, 5)] and len(got) == R.GAMES + 1
    assert R.pick_history([TH.name(T0, 0)]) == [TH.name(T0, 0)] and R.pick_history([]) == []


def test_a_small_zip_goes_whole():
    files = [('report.txt', b'status'), ('dump/mode.log', b'log\n' * 100), ('nv.tar', b'settings')]
    hist = [(TH.name(T0, 1, 'crash'), b'c' * 50), (TH.name(T0 + 60, 2), b'g' * 50)]
    data, kept, cuts = R.fit(files, hist, cap=100_000)
    assert cuts == [] and kept == [h[0] for h in hist]
    assert _names(data) == sorted(['dump/mode.log', 'nv.tar', 'report.txt'] +
                                  ['dump/pad_history/' + h[0] for h in hist])


def test_over_the_cap_it_drops_settings_then_keeps_the_newest_crash_and_fewer_games_then_trims_logs():
    crash = (TH.name(T0, 1, 'crash'), _noise(20_000, 1))
    games = [(TH.name(T0 + i * 600, 10 + i), _noise(20_000, 10 + i)) for i in range(5, 0, -1)]
    files = [('report.txt', b'status'), ('dump/mode.log', b'a log line\n' * 50)]
    data, kept, cuts = R.fit(files, [crash] + games, cap=90_000)           # 6 x 20 KB: 3 games fit
    assert kept == [crash[0]] + [g[0] for g in games[:3]] and len(data) <= 90_000
    assert cuts == ['of the game history only the newest crash and the last 3 games']
    data, kept, cuts = R.fit(files, [crash] + games, cap=30_000)
    assert kept == [crash[0]] and cuts == ['of the game history only the newest crash']
    # the settings go before the logs are cut
    data, kept, cuts = R.fit(files + [('nv.tar', _noise(40_000, 3))], [], cap=30_000)
    assert 'nv.tar' not in _names(data) and cuts == ['no settings snapshot']
    # then each log keeps its end, saying so
    big = [('report.txt', b'status'), ('var/log/messages', _noise(400_000, 4))]
    data, kept, cuts = R.fit(big, [], cap=100_000)
    assert cuts == ['the last 64 KB of each log'] and len(data) <= 100_000
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.read('var/log/messages').startswith(b'[Trimmed to fit the report: the last 64 KB of 391 KB.]')
        assert z.read('report.txt') == b'status'                           # the status is never cut
    with pytest.raises(ValueError, match='Grab logs'):
        R.fit([('report.txt', _noise(200_000, 5))], [], cap=100_000)


def test_a_settings_snapshot_too_big_to_go_costs_no_games():
    # the rig's Godzilla card: nv.tar is 11.7 MB, five games 23 KB each; the games all go, the snapshot not
    games = [(TH.name(T0 + i * 600, i), _noise(20_000, 20 + i)) for i in range(5, 0, -1)]
    files = [('report.txt', b'status'), ('dump/pad_nvram', _noise(70_000, 6)),
             ('dump/mode.log', b'a log line\n' * 50), ('nv.tar', _noise(400_000, 7))]
    data, kept, cuts = R.fit(files, games, cap=300_000)
    assert kept == [g[0] for g in games] and cuts == ['no settings snapshot']
    # the NVRAM image is never cut to its end like a log
    data, kept, cuts = R.fit(files[:3] + [('var/log/messages', _noise(400_000, 8))], [], cap=200_000)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert len(z.read('dump/pad_nvram')) == 70_000 and len(z.read('var/log/messages')) < 70_000
    # and the window names what went, not what was cut
    b = R._bundle(files, games, 'machine', 'm', 300_000)
    assert 'settings, audits and high scores' not in b['contents'], b['contents']
    assert 'game history: 5 games' in b['contents']


def test_no_crash_and_no_room_for_a_game_says_no_history():
    games = [(TH.name(T0 + i, i), _noise(30_000, i)) for i in range(3)]
    data, kept, cuts = R.fit([('report.txt', b's')], games, cap=20_000)
    assert kept == [] and cuts == ['no game history']


def _grab(dest_files):
    def grab(machine, dest, progress=None, history='all'):
        assert history == 'none'                   # the history comes cut down, below
        with zipfile.ZipFile(dest, 'w') as z:
            for n, d in dest_files:
                z.writestr(n, d)
        return len(dest_files), 0
    return grab


def test_gather_reads_the_logs_and_the_newest_history_from_the_machine(monkeypatch):
    files = {TH.name(T0 + i * 600, i): TH.game_file(T0 + i * 600) for i in range(8)}
    files[TH.name(T0 + 30, 50, 'crash')] = TH.game_file(T0 + 30, crash=True)
    m = TH.Machine(files)
    monkeypatch.setattr(C, 'grab_logs', _grab([('README.txt', b'r'), ('report.txt', b'== when'),
                                               ('dump/mode.log', b'mode'), ('padmode.txt', b'KR'),
                                               ('nv.tar', b'tar')]))
    monkeypatch.setattr(C, 'kind', lambda machine: 'stern')
    b = R.gather(m, 'Venom LE at 192.168.4.80')
    assert b['source'] == 'machine' and b['cuts'] == [] and b['size'] == len(b['data']) <= R.CAP
    assert b['history'] == [TH.name(T0 + 30, 50, 'crash')] + [TH.name(T0 + i * 600, i) for i in (7, 6, 5, 4, 3)]
    with zipfile.ZipFile(io.BytesIO(b['data'])) as z:
        assert z.read('dump/pad_history/' + TH.name(T0 + 30, 50, 'crash')) == files[TH.name(T0 + 30, 50, 'crash')]
        assert z.read('report.txt') == b'== when'
    assert b['contents'] == ["the machine's status (versions, card space, crash and health counts)", '1 log file',
                             'game history: the newest crash and 5 games', 'the installed modes',
                             'settings, audits and high scores']
    line = R.describe(b)
    assert line.startswith('machine-logs.zip, ') and 'Venom LE at 192.168.4.80' in line
    assert 'read from the machine' in line and 'right after this report' in line


def test_a_jjp_machine_goes_without_a_game_history(monkeypatch):
    monkeypatch.setattr(C, 'grab_logs', _grab([('report.txt', b'jjp'), ('journal.txt', b'j')]))
    monkeypatch.setattr(C, 'kind', lambda machine: 'jjp')
    b = R.gather(TH.Machine(), 'Wonka')
    assert b['history'] == [] and _names(b['data']) == ['journal.txt', 'report.txt']


def test_a_machine_that_is_off_sends_what_the_pc_kept(store):
    addr = '192.168.4.80'
    mid = H.id_for_address(addr)
    os.makedirs(H.folder(mid))
    for i in range(7):
        with open(os.path.join(H.folder(mid), TH.name(T0 + i * 600, i)), 'wb') as f:
            f.write(TH.game_file(T0 + i * 600))
    with open(os.path.join(H.folder(mid), TH.name(T0 + 10, 9, 'crash')), 'wb') as f:
        f.write(TH.game_file(T0 + 10, crash=True))
    with open(os.path.join(H.folder(mid), machine_cloud.CLOUD), 'w') as f:
        json.dump({'rows': [{'id': 'a', 'kind': 'crash', 'at': T0, 'body': 'SIGSEGV'}]}, f)
    assert R.kept_summary(addr) == {'games': 8, 'crashes': 1, 'reports': 1}   # the crashed game is a game too
    b = R.gather_kept(addr, 'Venom LE at ' + addr)
    assert b['source'] == 'pc' and len(b['history']) == R.GAMES + 1 and b['history'][0].endswith('.crash')
    names = _names(b['data'])
    assert 'about.txt' in names and 'cloud-reports.json' in names
    assert b['contents'] == ['game history: the newest crash and 5 games',
                             '1 crash report the machine sent on its own']
    assert 'what this computer had collected' in R.describe(b)
    assert R.gather_kept('192.168.9.9') is None and R.kept_summary('192.168.9.9')['games'] == 0


def test_the_machine_list_puts_the_one_send_to_machine_uses_first(monkeypatch):
    from pinball_decryptor.core import machine_backups, pad_ssh_key
    monkeypatch.setattr(machine_backups, 'known', lambda: [
        {'address': '10.0.0.2', 'id': 'a', 'game': 'venom_le', 'name': ''},
        {'address': '10.0.0.3', 'id': 'b', 'game': 'godzilla_le', 'name': 'Basement'}])
    monkeypatch.setattr(pad_ssh_key, 'last_address', lambda: '10.0.0.3')
    assert [(m['address'], m['label']) for m in R.machines()] == [
        ('10.0.0.3', 'Basement at 10.0.0.3'), ('10.0.0.2', 'Venom LE at 10.0.0.2')]
    assert R.answers('10.0.0.2', connect=lambda a: TH.Machine()) is True

    def refuse(a):
        raise OSError('no route')
    assert R.answers('10.0.0.2', connect=refuse) is False


def _report(**extra):
    r = {'text': 'The mode crashed at the start of ball 2', 'facts': [['App', 'v1']], 'log': ['a line']}
    r.update(extra)
    return r


def test_the_record_names_the_zip_and_the_saved_report_carries_it(tmp_path):
    assert 'Machine logs' not in P.as_text(_report())
    text = P.as_text(_report(machine_logs='machine-logs.zip, 12 KB (Venom LE), read from the machine: x.'))
    assert 'Machine logs: machine-logs.zip, 12 KB (Venom LE)' in text
    path = P.save_zip(_report(machine_zip=b'PK zip bytes'), str(tmp_path / 'r.zip'))
    with zipfile.ZipFile(path) as z:
        assert z.read('machine-logs.zip') == b'PK zip bytes' and 'report.txt' in z.namelist()


def test_a_waiting_zip_is_kept_until_it_goes(tmp_path):
    path = str(tmp_path / 'reports_cache.json')
    cache = P.load_cache(path)
    bundle = {'data': b'zipbytes', 'kb': 1, 'label': 'Venom'}
    R.queue(cache, path, 'rid-1', bundle, now=1000)
    R.queue(cache, path, 'rid-2', bundle, now=1000)
    P.save_cache(path, cache)
    cache = P.load_cache(path)                                    # kept across a restart
    assert sorted(R.waiting(cache)) == ['rid-1', 'rid-2']
    said = {'rid-1': 'wait', 'rid-2': 'sent'}
    seen = []

    def poster(url, key, rid, data):
        seen.append((rid, data))
        return said[rid]
    assert R.send_waiting(cache, path, 'http://svc', 'k', now=2000, poster=poster) == [('rid-1', 'wait'),
                                                                                       ('rid-2', 'sent')]
    assert seen == [('rid-1', b'zipbytes'), ('rid-2', b'zipbytes')]
    assert list(R.waiting(cache)) == ['rid-1'] and os.listdir(tmp_path / 'report_machine') == ['rid-1.zip']
    # a report that never gets filed: given up after a week
    assert R.send_waiting(cache, path, 'u', 'k', now=1000 + 8 * 86400, poster=poster) == [('rid-1', 'gone')]
    assert R.waiting(cache) == {} and os.listdir(tmp_path / 'report_machine') == []


def test_the_service_answers_map_to_wait_sent_and_gone(monkeypatch):
    import urllib.error
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(code):
        def urlopen(req, timeout):
            calls.append(json.loads(req.data))
            if code == 200:
                return Resp(b'{"ok": true, "follow_up": true}')
            raise urllib.error.HTTPError(req.full_url, code, 'x', {}, io.BytesIO(b'{"ok": false}'))
        return urlopen
    for code, want in ((200, 'sent'), (409, 'wait'), (429, 'wait'), (503, 'wait'), (404, 'gone'), (400, 'gone')):
        monkeypatch.setattr(R, 'urlopen', fake(code))
        assert R.post('http://svc', 'k', 'rid', b'zip') == want, code
    body = calls[0]
    assert body['follow_up'] is True and body['files'][0]['name'] == 'machine-logs.zip'
    assert body['files'][0]['type'] == 'application/zip' and body['message'] == R.MESSAGE

    def down(req, timeout):
        raise urllib.error.URLError('offline')
    monkeypatch.setattr(R, 'urlopen', down)
    assert R.post('http://svc', 'k', 'rid', b'zip') == 'wait'


def test_the_zip_fits_what_an_answer_can_carry():
    assert R.CAP < P.REPLY_MAX_BYTES and (R.CAP + 2) // 3 * 4 < P.REPLY_MAX_B64


# ------------------------------------------------------------------ the window
from tests.test_problem_report import app_with_worker, until, worker  # noqa: E402,F401


def test_the_window_ticks_the_logs_of_a_machine_that_answers_and_sends_them_onto_the_report(
        app_with_worker, monkeypatch):
    from pinball_decryptor.core import remote_send
    w, wk = app_with_worker
    monkeypatch.setattr(R, 'machines', lambda: [{'address': '10.0.0.7', 'id': 'x', 'label': 'Venom LE at 10.0.0.7'}])
    monkeypatch.setattr(R, 'answers', lambda address, connect=None: True)
    monkeypatch.setattr(remote_send, 'connect', lambda address, look=True: TH.Machine())
    bundle = {'data': b'PK-the-zip', 'size': 10, 'kb': 1, 'source': 'machine', 'label': 'Venom LE at 10.0.0.7',
              'contents': ['the installed modes'], 'history': [], 'cuts': []}
    monkeypatch.setattr(R, 'gather', lambda m, label, cap=R.CAP, progress=None: dict(bundle))
    monkeypatch.setenv('PAD_REPORT_MACHINE_RETRY_S', '0.3')
    w.call('shellx.report_open', '')
    assert until(w, lambda: (w.state('shellx')['report']['machine'] or {}).get('bundle'))
    m = w.state('shellx')['report']['machine']
    assert m['state'] == 'on' and m['include'] and m['bundle']['kb'] == 1 and m['address'] == '10.0.0.7'
    text = w.call('shellx.report_preview', 'The mode crashed at ball 2', '', True)['text']
    assert 'Machine logs: machine-logs.zip, 1 KB (Venom LE at 10.0.0.7), read from the machine' in text
    wk.follow_code, wk.follow_error = 409, 'not filed yet'           # the tracker has not filed it yet
    assert w.call('shellx.report_send', 'The mode crashed at ball 2', '', True) == {'sent': True}
    assert until(w, lambda: (w.state('shellx')['report']['last'] or {}).get('ok'))
    assert w.state('shellx')['report']['last'] == {'ok': True, 'id': 'r-1', 'machine': True}
    assert until(w, lambda: any(p[0] == '/v1/report/r-1/reply' for p in wk.posts))
    assert w.state('shellx')['report']['machine']['waiting'] == 1 and not wk.replies
    wk.follow_code = 200                                               # filed: the retry carries it
    assert until(w, lambda: wk.replies, timeout=15)
    rid, body = wk.replies[0]
    assert rid == 'r-1' and body['follow_up'] is True and body['message'] == R.MESSAGE
    import base64
    assert [(f['name'], base64.b64decode(f['b64'])) for f in body['files']] == [('machine-logs.zip', b'PK-the-zip')]
    assert until(w, lambda: w.state('shellx')['report']['machine']['waiting'] == 0)
    # the window starts afresh: the next report looks again
    assert w.state('shellx')['report']['machine']['bundle'] is None


def test_unticked_or_with_no_machine_nothing_changes(app_with_worker, monkeypatch):
    w, wk = app_with_worker
    monkeypatch.setattr(R, 'machines', lambda: [])
    w.call('shellx.report_open', '')
    assert w.state('shellx')['report']['machine']['state'] == 'none'
    assert 'Machine logs' not in w.call('shellx.report_preview', 'The mode crashed at ball 2', '', True)['text']
    w.call('shellx.report_send', 'The mode crashed at ball 2', '', True)
    assert until(w, lambda: (w.state('shellx')['report']['last'] or {}).get('ok'))
    assert w.state('shellx')['report']['last'] == {'ok': True, 'id': 'r-1'}
    assert [p[0] for p in wk.posts] == ['/v1/report']


def test_a_machine_that_is_off_offers_the_pcs_copy_unticked(app_with_worker, monkeypatch):
    w, wk = app_with_worker
    monkeypatch.setattr(R, 'machines', lambda: [{'address': '10.0.0.7', 'id': 'x', 'label': 'Venom LE at 10.0.0.7'}])
    monkeypatch.setattr(R, 'answers', lambda address, connect=None: False)
    monkeypatch.setattr(R, 'kept_summary', lambda address: {'games': 4, 'crashes': 1, 'reports': 2})
    monkeypatch.setattr(R, 'gather_kept', lambda address, label='', cap=R.CAP: {
        'data': b'PK', 'size': 2, 'kb': 1, 'source': 'pc', 'label': label, 'contents': ['game history: 4 games'],
        'history': [], 'cuts': []})
    w.call('shellx.report_open', '')
    assert until(w, lambda: w.state('shellx')['report']['machine']['state'] == 'off')
    m = w.state('shellx')['report']['machine']
    assert not m['include'] and m['kept'] == {'games': 4, 'crashes': 1, 'reports': 2}
    w.call('shellx.report_machine_include', True)
    assert until(w, lambda: w.state('shellx')['report']['machine']['bundle'])
    assert 'what this computer had collected' in w.call('shellx.report_preview', 'The mode crashed at ball 2', '',
                                                        True)['text']
