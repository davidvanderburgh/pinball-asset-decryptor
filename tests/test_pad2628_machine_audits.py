"""PAD-2628: the plays and coins report beyond Spike 2: each maker's counts read from its own settings backup.  Every save
here is made up."""
import hashlib
import json
import os
import sqlite3
import struct
import time
import zipfile

import pytest

from pinball_decryptor.core import audit_files as A, machine_audits as MA, machine_backups as B, machine_care as C, pad_ssh_key
from pinball_decryptor.plugins.ap import machine_audits as AP
from pinball_decryptor.plugins.bof import machine_audits as BOF
from pinball_decryptor.plugins.dp import machine_audits as DP
from pinball_decryptor.plugins.jjp import machine_audits as JJP
from pinball_decryptor.plugins.pb import machine_audits as PB
from pinball_decryptor.plugins.spooky import machine_audits as SPOOKY
from pinball_decryptor.plugins.stern import machine_audits as SA
from tests.test_machine_backups import _tar

T0 = time.mktime((2026, 11, 2, 12, 0, 0, 0, 0, -1))
MID = 'm1'


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(B, 'root', lambda: str(tmp_path / 'machine_backups'))
    monkeypatch.setattr(pad_ssh_key, 'KEY_DIR', str(tmp_path / 'keys'))
    return tmp_path


def _says(reader, files, game=''):
    """``{title: {name: what the report says}}`` of a backup with these files."""
    raw = _tar(files)
    tables = reader.tar_tables(raw, game) if hasattr(reader, 'tar_tables') else {}
    out = {}
    for title, figures in reader.read_tar(raw, game).items():
        rep = reader.report(figures, tables.get(title))
        names = [r['name'] for r in rep['rows']]
        assert len(set(names)) == len(names)                # the page and the periods go by name
        out[title] = {r['name']: MA.words(r['value'], r['kind']) for r in rep['rows']}
        out[title]['plays'] = rep['plays']
    return out


def _has(got, **want):
    assert {k: got.get(k) for k in want} == want


# ---------------------------------------------------------------- the saves
def _jjp(counts, broken=()):
    names = {'gamestarts': 'Games Started', 'gamesplayed': 'Games Played', 'ballsplayed': 'Balls Played',
             'gametime': 'Average Game Time', 'balltime': 'Average Ball Time', 'minuteson': 'Powered On Time',
             'earnings': 'Earnings', 'coinslot1': 'Coin Slot 1'}
    info = {'standard': [{'filename': k, 'name': n} for k, n in names.items()],
            'game': [{'filename': 'solos', 'name': 'Solos \xe9'}, {'filename': 'songtime', 'name': 'Average Song Time'}],
            'redemption': [{'filename': 'earnings_redemption', 'name': 'Earnings'}]}
    files = {'perm/vf/aud/' + k: struct.pack('<qqq', n, n, 1) for k, n in counts.items()}
    files.update({'perm/vf/aud/' + k: b'short' for k in broken})
    files['perm/vf/info/aud_info.json'] = json.dumps(info, ensure_ascii=False).encode('latin-1')
    files['perm/vf/info/game_info.json'] = '{"game_name": "GunsNRoses", "serial_number": "n\xb0 1"}'.encode('latin-1')
    return files


def _godot(**current):
    names = {'games_started': 'TOTAL GAMES/PLAYERS STARTED - SINCE DATA RESET', 'total_coins': 'TOTAL COINS INSERTED',
             'average_ball_time': 'AVERAGE BALL TIME', 'balls_finished': 'TOTAL BALLS FINISHED',
             'replay_streak': 'REPLAYS CURRENT LOSING STREAK'}
    return ('[standard]\n\n' + '\n'.join('%s=%s' % (k, json.dumps({'current': v, 'display_string': names[k]}, indent=0))
                                        for k, v in current.items()) + '\n').encode()


def _pb(title, counts, features=(), cents=25):
    d = bytearray(0x20000)
    for name, at in PB._COMMON:
        struct.pack_into('<I', d, PB._BLOCK + PB._SYSTEM + at, counts.get(name, 0))
    struct.pack_into('<I', d, PB._BLOCK + PB._SYSTEM + 0x44, counts.get('balls', 0))
    s = counts.get('seconds', 0)
    struct.pack_into('<HBB', d, PB._BLOCK + PB._SYSTEM + 0x98, s // 3600, s % 3600 // 60, s % 60)
    struct.pack_into('<I', d, PB._BLOCK + PB._SYSTEM + PB._KEPT_UNITS, counts.get('kept units', 0))
    for name, at in PB._GROUPS:
        struct.pack_into('<I', d, PB._BLOCK + PB._SYSTEM + at, counts.get(name, 0))
    d[PB._UNITS:PB._UNITS + 4], d[PB._CENTS] = bytes([1, 4, 1, 1]), cents
    for name, at in PB._features(title):
        struct.pack_into('<I', d, PB._BLOCK + at, dict(features).get(name, 0))
    struct.pack_into('<I4xQQB7x', d, 64, 2, 0, PB._LEN, sum(d[PB._BLOCK:PB._BLOCK + PB._LEN]) & 0xFF)
    return {'nvram/%s.nvr' % title: bytes(d)}


def _ap(games, minutes, balls, earned):
    return {'local_config/game_user_data.yaml': (
        'Audits:\n  Total Games Played: %d\n  Total Balls Played: %d\n  Total Minutes: %s\n  Total Earnings: \'%s\'\n'
        '  Coin Slot 1: 4\n  Avg Score: 104\n  Lower Catapult Accuracy: 100%%\n  Avg Ball Time: 00:30\n  Tilts: 2\nSettings:\n  Balls Per Game: 3\n' % (games, balls, minutes, earned)).encode()}


def _dp(tmp_path, games, coins=0):
    """*games*: (score, balls, seconds, player number, finished)."""
    path = tmp_path / 'made.db'
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE game (id INTEGER PRIMARY KEY, created TEXT)')
    db.execute('CREATE TABLE game_player (id INTEGER PRIMARY KEY, game_id INT, player_nr INT, score INT, balls INT, '
               'extraballs INT, game_time INT, finished INT)')
    db.execute('CREATE TABLE audit (id INTEGER PRIMARY KEY, title TEXT, value INT)')
    db.execute("INSERT INTO game VALUES (1, '2026-11-02 12:00:00')")
    db.executemany('INSERT INTO game_player (game_id, score, balls, game_time, player_nr, finished, extraballs) '
                   'VALUES (1, ?, ?, ?, ?, ?, 0)', games)
    db.execute("INSERT INTO audit VALUES (19, 'Coins', ?)", (coins,))
    db.commit()
    db.close()
    return {'database/database.db': path.read_bytes()}


# ---------------------------------------------------------------- what each says
def test_jersey_jack():
    got = _says(JJP, _jjp({'gamesplayed': 4, 'ballsplayed': 12, 'gametime': 600, 'balltime': 480, 'minuteson': 90,
                           'earnings': 250, 'coinslot1': 10, 'solos': 7, 'songtime': 120}, broken=['gamestarts']))
    _has(got['GunsNRoses'], **{'Games Played': '4', 'Average Game Time': '2:30', 'Average Ball Time': '0:40',
                               'Powered On Time': '1 h 30 min', 'Earnings': '2.50', 'Coin Slot 1': '10',
                               'Games Started': '0', 'Average Song Time': '0:10', 'plays': 4})
    # the redemption page is not on the machine's menu
    assert 'Redemption: Earnings' not in got['GunsNRoses'] and 'Earnings (2)' not in got['GunsNRoses']
    assert JJP.label('GunsNRoses') == "Guns N' Roses" and JJP.label('TheGodfather') == 'The Godfather'
    # nothing of the machine's own but its game's name is read from the file that also has its serial number
    assert 'n\xb0 1' not in json.dumps(got, ensure_ascii=False)


@pytest.mark.parametrize('reader,folder,title', [
    (BOF, 'app_userdata/GDHarvest', 'dune'), (BOF, 'app_userdata/GDCraze', 'labyrinth'),
    (SPOOKY, 'home/pin/.local/share/godot/app_userdata/GDToons', 'legends_of_tera')])
def test_the_godot_games(reader, folder, title):
    good = _godot(games_started=8, total_coins=16, average_ball_time=42500, balls_finished=20, replay_streak=3)
    got = _says(reader, {folder + '/user_audits.cfg': good})
    _has(got[title], **{'TOTAL GAMES/PLAYERS STARTED - SINCE DATA RESET': '8', 'TOTAL COINS INSERTED': '16',
                        'AVERAGE BALL TIME': '0:42'})
    assert reader.label(title)
    # cut short by a power cut: the game's own second copy says it
    assert _says(reader, {folder + '/user_audits.cfg': good[:120], folder + '/user_audits_backup.cfg': good}) == got
    assert _says(reader, {folder + '/user_audits.cfg': good[:60]}) == {}


def test_pinball_brothers():
    save = _pb('queen', {'COIN 1': 10, 'COIN 2': 2, 'TOTAL PLAYS': 4, 'balls': 12, 'seconds': 600, 'TILTS': 1,
                         'MINUTES ON': 61, 'kept units': 8, '120-150 SEC.': 3, 'ABOVE 500 MIL.': 1}, {'MAGIC LIT': 5})
    got = _says(PB, save)
    _has(got['queen'], **{'TOTAL EARNINGS': '6.50', 'RECENT EARNINGS': '4.50', '120-150 SEC.': '3',
                          'ABOVE 500 MIL.': '1', '0-10 MIL.': '0', 'TOTAL PLAYS': '4', 'AVG. BALL TIME': '0:50', 'TILTS': '1',
                          'TIME PER CREDIT': '2:30', 'TILTS (% of games)': '25%', 'MINUTES ON': '1 h 1 min',
                          'MAGIC LIT': '5'})
    bad = bytearray(save['nvram/queen.nvr'])
    bad[PB._BLOCK + PB._SYSTEM] ^= 1                        # its sum doesn't match any more
    assert PB.read_tar(_tar({'nvram/queen.nvr': bytes(bad)})) == {} == PB.read_tar(_tar({'nvram/queen.nvr': b'x'}))


def test_american_pinball():
    got = _says(AP, _ap(4, 10.5, 12, '1,234.50'), 'houdini')
    _has(got['houdini'], **{'Total Games Played': '4', 'Average Game Time': '2:37', 'Average Ball Time': '0:52',
                            'Total Earnings': '1,234.50', 'Coin Slot 1': '4', 'Tilts': '2',
                            'Avg Score': '104', 'Lower Catapult Accuracy (%)': '100'})
    assert 'Balls Per Game' not in got['houdini'] and AP.read_tar(_tar({'local_config/game_user_data.yaml': b'\0'})) == {}


def test_dutch_pinball(tmp_path):
    got = _says(DP, _dp(tmp_path, [(1_500_000, 3, 300, 1, 1), (9_000_000, 3, 500, 2, 0)], coins=6), 'tbl')
    _has(got['tbl'], **{'Total Games': '2', 'Total Coins': '6', 'Average Game Time': '6:40', 'Average Score': '1,500,000',
                        'Average Ball Time': '2:13',
                        '0M - 2M Scores': '1', '8M - 10M Scores': '1', 'Unfinished Games': '1', '2 Player Games': '1'})


def test_spooky_unity_json():
    def save(**counts):
        return {'game/_game_audits.json': json.dumps({k: {'display_string': k.replace('_', ' '), 'value': v}
                                                      for k, v in counts.items()}).encode()}
    got = _says(SPOOKY, save(coins_inserted=6, games_played=4, total_seconds_played=600, average_game_length=150,
                             total_modes_started=6, average_modes_started=1))
    _has(got['evil_dead'], **{'GAMES PLAYED': '4', 'COINS INSERTED': '6', 'AVERAGE GAME LENGTH': '2:30',
                              'AVERAGE MODES STARTED': '1.50'})
    got = _says(SPOOKY, save(games_played=4, left_coins_inserted=3, right_coins_inserted=5), 'halloween_78')
    _has(got['halloween_78'], **{'GAMES PLAYED': '4', 'TOTAL COINS INSERTED': '8'})
    # an Ultraman never counts its coins, so its report has no total of them
    assert 'TOTAL COINS INSERTED' not in _says(SPOOKY, save(games_played=4, left_coins_inserted=0, right_coins_inserted=0),
                                               'ultraman')['ultraman']


def test_spooky_the_others():
    got = _says(SPOOKY, {'game/code/config/beetlejuice_audits.json': json.dumps(
        {'BEETLEJUICE SOFTWARE VERSION': '1', 'TOTAL GAMES PLAYED': 4, 'TOTAL ON TIME': '61', 'EARNINGS': 250}).encode()})
    _has(got['beetlejuice'], **{'TOTAL GAMES PLAYED': '4', 'TOTAL ON TIME': '1 h 1 min', 'EARNINGS': '2.50'})
    got = _says(SPOOKY, {'game/code/config/settings.json': json.dumps(
        {'games_played': [3, 1, 0, 0, 1], 'cooperative_games_played': 1, 'total_on_time_minutes': 120}).encode()})
    _has(got['scooby_doo'], **{'TOTAL GAMES PLAYED': '5', '1 PLAYER GAMES PLAYED': '3', 'TOTAL ON TIME': '2 h 0 min'})
    audits = b'Audits:\n  Avg Ball Time: \'0:50\'\n  Avg Score: 3600\n  Avg Game Time: \'2:30\'\n  Balls Played: 12\n  Games Played: 4\n' \
             b'Coin Op Audits:\n  Total Coin Count: 6\n'
    got = _says(SPOOKY, {'game/RickAndMorty/config/game_user_data.yaml': audits})
    _has(got['rick_and_morty'], **{'Games Played': '4', 'Avg Ball Time': '0:50', 'Avg Game Time': '2:30',
                                   'Total Coin Count': '6', 'Avg Score': '3,600'})
    # a settings file of the same path that is no list of counts, or is damaged, gives nothing
    for path in ('game/code/config/settings.json', 'game/_game_audits.json', 'game/code/config/game_user_data.yaml'):
        assert SPOOKY.read_tar(_tar({path: b'{"volume": 3}'})) == {} == SPOOKY.read_tar(_tar({path: b'{"cut sho'}))


def test_a_spike_3_programs_list_is_read():
    va, text, at = 0x10000, bytearray(b'\0' * 0x80), {}
    rows = [('INVALID', 0, 1, 0, 0), ('TOTAL PLAYS', 0x500, 1, 0, 0), ('RAMPS', 0, 1, 40, 0), ('SECRET', 0, 1, 41, 2)]
    for cap, *_ in rows:
        at[cap] = va + len(text)
        text += cap.encode() + b'\0'
    text += b'\0' * (-len(text) % 8)
    for cap, fn, kind, rid, flags in rows + [('INVALID', 1, 0, 0, 0x12345)]:
        text += SA._ROW_WIDE.pack(fn, at[cap], 0, 0, kind, rid, 0, flags, 0)
    head = bytearray(b'\x7fELF\x02\x01' + b'\0' * 58)
    struct.pack_into('<Q', head, 0x20, 0x40)
    struct.pack_into('<HHH', head, 0x34, 64, 56, 1)
    struct.pack_into('<H', head, 0x12, 183)
    text[:0x40] = head
    text[0x40:0x78] = struct.pack('<IIQQQQQQ', 1, 5, 0, va, va, len(text), len(text), 8)
    assert SA.audit_table(bytes(text)) == [['TOTAL PLAYS', 1, False, True], ['RAMPS', 1, False, False],
                                           ['SECRET', 1, True, False]]


# ---------------------------------------------------------------- over time
def _over_time(mfr, reader, saves, title, game=''):
    """Each save a week after the one before, through the same path a settings backup takes; the page of the last week."""
    for i, files in enumerate(saves):
        raw = _tar(files)
        if hasattr(reader, 'tar_tables'):
            MA._learned(reader.tar_tables(raw, game))
        MA.add(MID, title, reader.read_tar(raw, game)[title], T0 + i * 7 * MA.DAY)
    page = MA.build(mfr, MID, title, 'week', now=T0 + (len(saves) - 1) * 7 * MA.DAY)
    return page, {r['name']: r for r in page['rows']}


def test_a_weeks_average_is_its_own_and_money_is_money(home):
    page, rows = _over_time('jjp', JJP, [
        _jjp({'gamesplayed': 4, 'ballsplayed': 12, 'balltime': 480, 'earnings': 250}),
        _jjp({'gamesplayed': 6, 'ballsplayed': 18, 'balltime': 1080, 'earnings': 375})], 'GunsNRoses')
    assert (rows['Games Played']['period_text'], rows['Average Ball Time']['period_text'],
            rows['Earnings']['period_text']) == ('2', '1:40', '1.25')
    assert rows['Average Ball Time']['text'] == '1:00'
    assert page['headline'][0] == ['Games Played', 'Games played'] and page['label'] == "Guns N' Roses" and not page['late']
    text = MA.to_csv(page)
    assert 'Earnings,3.75,1.25,1.25\r\n' in text and 'Average Ball Time (seconds),60,100,100\r\n' in text


def test_an_averages_rounding_is_no_reset_but_a_reset_is(home):
    def save(avg, balls):
        return {'app_userdata/GDHarvest/user_audits.cfg': _godot(games_started=balls, average_ball_time=avg,
                                                                balls_finished=balls, replay_streak=2)}
    page, rows = _over_time('bof', BOF, [save(60000, 100), save(59000, 101)], 'dune')
    assert rows['AVERAGE BALL TIME']['period'] == 0         # 6000 s then 5959: nothing, not 5959 s for one ball
    assert rows['REPLAYS CURRENT LOSING STREAK']['period'] is None      # not a running total
    assert all(w['v']['REPLAYS CURRENT LOSING STREAK'] is None for w in page['weeks'])
    MA.add(MID, 'dune', BOF.read_tar(_tar(save(30000, 2)))['dune'], T0 + 14 * MA.DAY)
    page = MA.build('bof', MID, 'dune', 'week', now=T0 + 14 * MA.DAY)
    assert {r['name']: r for r in page['rows']}['AVERAGE BALL TIME']['period'] == 30       # reset: its balls went down too


def test_audits_reset_on_the_machine_count_from_zero(home):
    MA._learned(PB.tar_tables(_tar(_pb('queen', {}))))
    for i, counts in enumerate(({'COIN 1': 40, 'TOTAL PLAYS': 20, 'balls': 60, 'seconds': 3000},
                                {'COIN 1': 4, 'TOTAL PLAYS': 2, 'balls': 6, 'seconds': 360, 'kept units': 40})):
        MA.add(MID, 'queen', PB.read_tar(_tar(_pb('queen', counts)))['queen'], T0 + i * 7 * MA.DAY)
    rows = {r['name']: r for r in MA.build('pb', MID, 'queen', 'week', now=T0 + 7 * MA.DAY)['rows']}
    assert (rows['TOTAL PLAYS']['period'], rows['AVG. BALL TIME']['period']) == (2, 60)
    assert (rows['TOTAL EARNINGS']['text'], rows['TOTAL EARNINGS']['period_text']) == ('11.00', '1.00')


def test_a_dutch_score_that_moves_on_is_no_reset(home, tmp_path):
    first = [(1_500_000, 3, 300, 1, 0), (1_000_000, 3, 300, 1, 1)]
    _page, rows = _over_time('dp', DP, [_dp(tmp_path, first), _dp(tmp_path, [(9_000_000, 3, 500, 1, 1), first[1]])],
                             'tbl', 'tbl')
    assert rows['0M - 2M Scores']['period'] == 0 and rows['8M - 10M Scores']['period'] == 1


def test_a_game_with_no_headline_row_still_has_a_page(home):
    MA._learned({'dune': [['x', 'ODD COUNT', A.COUNT]]})
    MA.add(MID, 'dune', {'x': 3}, T0)
    assert MA.build('bof', MID, 'dune', now=T0)['headline'] == [['ODD COUNT', 'ODD COUNT']]
    MA.add(MID, 'winchester', {'x': 3}, T0)                 # and one with no names at all is as one never read
    assert MA.build('bof', MID, 'winchester', now=T0) is None


# ---------------------------------------------------------------- with the backups and the page
def test_every_makers_backup_adds_a_reading_and_keeps_its_mark(home):
    files = {'jjp': _jjp({'gamesplayed': 4}), 'pb': _pb('queen', {'TOTAL PLAYS': 4}), 'ap': _ap(4, 10, 12, '0.00'),
             'bof': {'app_userdata/GDHarvest/user_audits.cfg': _godot(games_started=4)},
             'dp': _dp(home, [(1, 3, 300, 1, 1)] * 4),
             'spooky': {'game/_game_audits.json': b'{"games_played": {"value": 4}}'}}
    assert set(files) == set(MA.MAKERS) - {'stern'}
    for key, save in files.items():
        root = C.PROFILES[key]['root']
        path = str(home / (key + '.zip'))
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr(C.MANIFEST, json.dumps({'kind': 'pad-machine-settings', 'maker': key, 'root': root, 'game': 'x',
                                               'files': {n: hashlib.sha1(d).hexdigest() for n, d in save.items()}}))
            z.writestr(root + '.tar', _tar(save))
        assert C.PROFILES[key]['tar'] == root + '.tar'
        B._mark(path, 'send', T0)
        assert MA._add_zip(key, path, T0) == 1, key
        (title,) = MA.titles(key)
        assert MA.maker(key).report(MA.readings(key, title)[-1]['v'], MA.names(title))['plays'] == 4


@pytest.mark.parametrize('a,b,same', [
    ('GunsNRoses', 'gunsnroses', True), ('TheGodfather', 'godfather', True), ('lab', 'labyrinth', True),
    ('godzilla_le', 'godzilla_pro', False), ('', '', False), (None, 'dune', False), ('dune', 'dune', True)])
def test_a_machines_own_word_for_its_game_finds_its_row(a, b, same):
    assert pad_ssh_key.same_game(a, b) is same


def test_a_makers_reader_is_whole():
    for key in MA.MAKERS:
        m = MA.maker(key)
        assert m.HEADLINE and callable(m.read_tar) and callable(m.report), key
        assert hasattr(m, 'tar_tables') or hasattr(m, 'card_tables') or m.report({}, None)['rows'], key
    assert MA.maker('cgc') is None and not MA.offered('pedretti')


def test_the_packaged_app_has_every_reader():
    """The readers are imported by name, which PyInstaller doesn't see."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for script in ('build_linux.sh', 'build_macos.sh'):
        with open(os.path.join(here, 'installer', script), encoding='utf-8') as f:
            text = f.read()
        assert [k for k in MA.MAKERS if '"pinball_decryptor.plugins.%s.machine_audits"' % k not in text] == [], script
