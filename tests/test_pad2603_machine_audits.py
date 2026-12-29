"""PAD-2603: the operator's report of My machines: a machine's audits read from its settings backups, kept each time,
counted week by week and saved as CSV."""
import csv
import hashlib
import io
import struct
import time

import pytest

from pinball_decryptor.core import machine_audits as MA, machine_backups as B, pad_ssh_key, remote_send
from pinball_decryptor.plugins.stern import machine_audits as SA
from tests.test_machine_backups import HK, Machine, _tar

DAY = MA.DAY
T0 = time.mktime((2026, 11, 2, 12, 0, 0, 0, 0, -1))
STORE = 'nv/godzilla_le/NVM/%08x'
MID = 'm1'


def _record(name, a, b=0, spoil=False):
    abc = struct.pack('<III', a, b, a)
    check = ~sum(abc) & 0xFFFF
    return hashlib.sha1(name.encode()).digest() + struct.pack('<HH', 1, 1) + abc + struct.pack('<HH', check ^ spoil, 0)


def _nvm(figures, bad=()):
    """A settings store with these audits and no adjustments."""
    head = bytearray(208)
    head[:4] = b'MAP0'
    struct.pack_into('<HH', head, 0x3C, len(figures), 0)
    return bytes(head) + b''.join(_record(n, v, spoil=n in bad) for n, v in figures.items())


def _figures(plays, balls=3, secs=60, left=0, right=0, **more):
    return {SA._REGULAR: plays, 'TOTAL BALLS PLAYED': plays * balls, SA._BALL_TIME: plays * balls * secs,
            SA._GAME_TIME: plays * (balls * secs + 20), 'COINS THROUGH LEFT SLOT': left,
            'COINS THROUGH RIGHT SLOT': right, **more}


def _keyed(figures):
    return {SA.key(n): v for n, v in figures.items()}


def _rows(rep):
    return {r['name']: r for r in rep['rows']}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(B, 'root', lambda: str(tmp_path / 'machine_backups'))
    monkeypatch.setattr(pad_ssh_key, 'KEY_DIR', str(tmp_path / 'keys'))
    pad_ssh_key.remember_machine('192.168.4.77', HK, 'godzilla_le')
    return tmp_path


# ---------------------------------------------------------------- the reader
def test_a_store_reads_to_its_counts_and_a_damaged_record_is_left_out():
    got = SA.parse_audits(_nvm({'TILTS': 7, 'TOTAL SPECIALS': 0, 'METER CLICKS': 9}, bad=('METER CLICKS',)))
    assert got == {SA.key('TILTS'): 7, SA.key('TOTAL SPECIALS'): 0}
    with pytest.raises(ValueError):
        SA.parse_audits(b'something else' * 20)


def test_a_backup_gives_each_games_newest_store_that_reads():
    raw = _tar({STORE % 9: _nvm({'TILTS': 1}), STORE % 0x10: _nvm({'TILTS': 2}), STORE % 0x11: b'cut short',
                'nv/godzilla_le/NVRAM/00000014': b'not a store', 'nv/rush_le/NVM/00000001': _nvm({'TILTS': 5})})
    assert SA.read_tar(raw) == {'godzilla_le': {SA.key('TILTS'): 2}, 'rush_le': {SA.key('TILTS'): 5}}


def test_the_report_works_out_the_menus_own_sums():
    rows = _rows(SA.report(_keyed(_figures(10, secs=75, left=30, right=12, **{
        'REPLAY 1 AWARDS': 2, 'TOTAL EXTRA BALLS': 1, 'LEFT DRAINS': 8, 'RIGHT DRAINS': 7}))))
    assert {n: rows[n]['value'] for n in ('TOTAL PLAYS', 'TOTAL COINS', 'AVERAGE BALL TIME', 'AVERAGE GAME TIME',
                                          'REPLAY PERCENTAGE', 'EXTRA BALL PERCENTAGE', 'CENTER DRAINS')} == {
        'TOTAL PLAYS': 10, 'TOTAL COINS': 42, 'AVERAGE BALL TIME': 75, 'AVERAGE GAME TIME': 245,
        'REPLAY PERCENTAGE': 20, 'EXTRA BALL PERCENTAGE': 10, 'CENTER DRAINS': 15}


def _program(rows):
    """A 32-bit ELF with an audit table of (caption, fn, type, id, flags), first row INVALID, another table after it."""
    va, text = 0x10000, bytearray(b'\0' * 0x80)
    at = {}
    for cap in ['INVALID', *[r[0] for r in rows]]:
        at[cap] = va + len(text)
        text += cap.encode() + b'\0'
    text += b'\0' * (-len(text) % 4)
    for cap, fn, kind, rid, flags in [('INVALID', 0, 1, 0, 0), *rows]:
        text += struct.pack('<IIIIHHII', fn, at[cap], 0, 0, kind, rid, 0, flags)
    text += struct.pack('<IIIIHHII', 1, at['INVALID'], 0, 0, 0, 0, 0, 0x12345)
    elf = bytearray(b'\x7fELF\x01\x01' + b'\0' * 46)
    struct.pack_into('<I', elf, 0x1c, 0x34)
    struct.pack_into('<HH', elf, 0x2a, 32, 1)
    elf += struct.pack('<8I', 1, 0, va, va, len(text), len(text), 5, 4)
    text[:len(elf)] = elf
    return bytes(text)


def test_the_titles_own_list_is_read_from_its_program():
    elf = _program([('TOTAL PLAYS', 0x500, 1, 0, 0), ('GODZILLA RAMPS', 0, 1, 40, 0), ('SECRET', 0, 1, 41, 2),
                    ('TOTAL EARNINGS', 0x600, 5, 0, 0)])
    table = SA.audit_table(elf)
    assert table == [['TOTAL PLAYS', 1, False, True], ['GODZILLA RAMPS', 1, False, False], ['SECRET', 1, True, False],
                     ['TOTAL EARNINGS', 5, False, True]]
    rep = SA.report(_keyed({SA._REGULAR: 3, 'GODZILLA RAMPS': 11, 'SECRET': 4}), table)
    assert [(r['name'], r['value']) for r in rep['rows']] == [('TOTAL PLAYS', 3), ('GODZILLA RAMPS', 11)]
    assert rep['left_out'] == ['TOTAL EARNINGS'] and rep['unnamed'] == 0
    assert SA.report(_keyed({'GODZILLA RAMPS': 11}))['unnamed'] == 1        # kept, and counted, without a name
    assert SA.audit_table(b'no program') == []


@pytest.mark.parametrize('name, kind, count', [('TOP MAGNET ON', 8, 3_725_900), ('MECHSUIT MBALL TIME', 13, 3725)])
def test_a_titles_own_times_read_as_times(name, kind, count):
    r = SA.report(_keyed({name: count}), [[name, kind, False, False]])['rows'][0]
    assert MA.words(r['value'], r['kind']) == '1 h 2 min'


# ---------------------------------------------------------------- the history
def test_two_reads_a_week_apart_give_the_weeks_difference(home):
    MA.add(MID, 'godzilla_le', _keyed(_figures(100, secs=60, left=50)), T0)
    MA.add(MID, 'godzilla_le', _keyed(_figures(144, secs=60, left=80)), T0 + 7 * DAY + 900)
    p = MA.build('stern', MID, 'godzilla_le', 'week', now=T0 + 7 * DAY + 1000)
    r = _rows(p)
    assert (r['TOTAL PLAYS']['value'], r['TOTAL PLAYS']['period']) == (144, 44)
    assert (r['TOTAL COINS']['value'], r['TOTAL COINS']['period_text']) == (80, '30')
    assert r['AVERAGE BALL TIME']['text'] == '1:00'
    assert [(w['v']['TOTAL PLAYS'], w['shared']) for w in p['weeks']] == [(44, False)]


def test_an_average_is_the_periods_own_not_the_difference_of_two(home):
    MA.add(MID, 'godzilla_le', _keyed(_figures(100, secs=60)), T0)
    second = _keyed(_figures(100, secs=60))
    for n, v in _keyed(_figures(10, secs=120)).items():
        second[n] += v
    MA.add(MID, 'godzilla_le', second, T0 + 7 * DAY)
    r = _rows(MA.build('stern', MID, 'godzilla_le', 'week', now=T0 + 7 * DAY))['AVERAGE BALL TIME']
    assert (r['text'], r['period_text']) == ('1:05', '2:00')


def test_a_reset_on_the_machine_counts_from_zero(home):
    MA.add(MID, 'godzilla_le', _keyed(_figures(100, left=90)), T0)
    MA.add(MID, 'godzilla_le', _keyed(_figures(103, left=4)), T0 + 2 * DAY)
    r = _rows(MA.build('stern', MID, 'godzilla_le', 'week', now=T0 + 2 * DAY))
    assert (r['TOTAL PLAYS']['period'], r['TOTAL COINS']['period']) == (3, 4)


def test_settings_put_back_are_not_counted_as_played(home):
    MA.add(MID, 'godzilla_le', _keyed(_figures(10)), T0)
    MA.add(MID, 'godzilla_le', _keyed(_figures(500)), T0 + DAY, back=True)
    MA.add(MID, 'godzilla_le', _keyed(_figures(502)), T0 + 2 * DAY)
    assert _rows(MA.build('stern', MID, 'godzilla_le', 'week', now=T0 + 2 * DAY))['TOTAL PLAYS']['period'] == 2


def test_the_same_counts_again_only_move_the_reading_on(home):
    f = _keyed(_figures(10))
    assert MA.add(MID, 'godzilla_le', f, T0) and not MA.add(MID, 'godzilla_le', f, T0 + 3 * DAY)
    assert not MA.add(MID, 'godzilla_le', _keyed(_figures(11)), T0 + DAY)       # older than the last one
    got = MA.readings(MID, 'godzilla_le')
    assert [(r['stamp'], r['until']) for r in got] == [(T0, T0 + 3 * DAY)]


@pytest.mark.parametrize('days, plays, want', [
    ((0, 7.2, 13.9), (1, 11, 31), [(10, False), (20, False)]),          # about weekly: each week is its own
    ((0, 21), (0, 10), [(3, True), (4, True), (3, True)]),              # three weeks unread: shared, adds up
    ((0, 3, 10), (0, 5, 25), [(20, False)]),                            # the part week at the start isn't shown
    ((0, 2), (0, 5), [(5, False)]),
    ((0,), (5,), []),
])
def test_weeks_end_at_the_last_reading(days, plays, want):
    k = SA.key(SA._REGULAR)
    got = [{'stamp': T0 + d * DAY, 'until': T0 + d * DAY, 'v': {k: n}} for d, n in zip(days, plays)]
    assert [(w['v'].get(k, 0), w['shared']) for w in MA.weekly(got)] == want


def test_the_report_saves_as_csv(home):
    MA.add(MID, 'godzilla_le', _keyed(_figures(100, secs=60)), T0)
    MA.add(MID, 'godzilla_le', _keyed(_figures(144, secs=60)), T0 + 7 * DAY)
    rows = list(csv.reader(io.StringIO(MA.to_csv(MA.build('stern', MID, 'godzilla_le', 'week', now=T0 + 7 * DAY)))))
    assert rows[0] == ['Audit', 'Total on 2026-11-09', 'Since 2026-11-02', 'Week of 2026-11-02']
    by = {r[0]: r[1:] for r in rows[1:]}
    assert by['TOTAL PLAYS'] == ['144', '44', '44'] and by['AVERAGE BALL TIME (seconds)'] == ['60', '60', '60']


def test_only_a_maker_whose_counts_are_read_is_offered(home):
    assert MA.offered('stern') and MA.offered('jjp') and not MA.offered('cgc')
    assert MA.build('cgc', MID, 'x') is None and MA.build('stern', MID, 'never read') is None


# ---------------------------------------------------------------- with the backups
def test_every_backup_adds_a_reading_and_a_restore_adds_no_plays(home):
    m = Machine({STORE % 1: _nvm(_figures(10))})
    mid = B.machine_id(HK, '192.168.4.77')
    assert B.take(m, mid, 5, force=True)
    m.nv = {STORE % 2: _nvm(_figures(14))}
    second = B.take(m, mid, 5, force=True)
    assert second
    plays = [r['v'][SA.key(SA._REGULAR)] for r in MA.readings(mid, 'godzilla_le')]
    assert plays == [10, 14]
    B.restored(m, min(B.kept(mid), key=lambda b: b['stamp'])['path'])
    last = MA.readings(mid, 'godzilla_le')[-1]
    assert last['back'] and last['v'][SA.key(SA._REGULAR)] == 10


def test_backups_from_before_are_the_history_the_first_time(home, monkeypatch):
    m = Machine({STORE % 1: _nvm(_figures(10))})
    mid = B.machine_id(HK, '192.168.4.77')
    with monkeypatch.context() as p:
        p.setattr(MA, 'note', lambda *a, **k: 0)            # an app from before the report
        B.take(m, mid, 5, force=True)
    assert MA.titles(mid) == []
    MA.seed(mid)
    assert MA.titles(mid) == ['godzilla_le'] and len(MA.readings(mid, 'godzilla_le')) == 1


def test_a_backup_is_kept_even_when_its_counts_cannot_be_read(home, monkeypatch):
    monkeypatch.setattr(SA, 'read_tar', lambda raw: 1 / 0)
    mid = B.machine_id(HK, '192.168.4.77')
    assert B.take(Machine({STORE % 1: _nvm(_figures(10))}), mid, 5, force=True) and len(B.kept(mid)) == 1


def test_the_report_opens_reads_and_saves_from_my_machines(tmp_path, monkeypatch, home):
    from tests.webui_harness import web_app
    from pinball_decryptor.core import lineage
    from pinball_decryptor.plugins.stern import multiimage
    card = tmp_path / 'godzilla_le-1_16_0.raw'
    card.write_bytes(b'x' * 4096)
    monkeypatch.setattr(lineage, 'card_print', lambda p, measure=False: {
        'print': 'p' * 40, 'sidx': 'godzilla_le-1_16_0', 'label': 'Godzilla LE 1.16', 'official': True,
        'manufacturer': 'stern'})
    monkeypatch.setattr(multiimage, 'game_programs', lambda image: [('godzilla_le', _program(
        [('TOTAL PLAYS', 0x500, 1, 0, 0), ('GODZILLA RAMPS', 0, 1, 40, 0)]))])
    m = Machine({STORE % 1: _nvm({SA._REGULAR: 10, 'GODZILLA RAMPS': 6})})
    monkeypatch.setattr(B, '_connect', lambda address, timeout=10: m)
    monkeypatch.setattr(remote_send, 'connect', lambda address, log=None: m)
    with web_app(tmp_path) as w:
        def until(pred):
            for _ in range(400):
                w.drain()
                if pred():
                    return True
                time.sleep(0.02)
            return False

        def audits():
            return w.state('shellx').get('audits') or {}

        def rows():
            return (w.state('shellx').get('machines') or {}).get('rows') or []
        mid = w.call('shellx.machines_add', str(card), 'Basement Godzilla')
        assert until(lambda: rows() and rows()[0]['report'] and rows()[0]['backup_machines'])
        assert w.call('shellx.machines_report', mid)
        assert until(lambda: audits() and not audits()['busy'])
        assert audits()['page'] is None and audits()['can_read'] and not audits()['note']
        assert w.call('shellx.machines_report_read')
        assert until(lambda: audits().get('page'))
        assert {r['name']: r['value'] for r in audits()['page']['rows']} == {'TOTAL PLAYS': 10, 'GODZILLA RAMPS': 6}
        out = tmp_path / 'report.csv'
        monkeypatch.setattr(w.window, 'ask_save', lambda *a, **k: str(out))
        assert w.call('shellx.machines_report_save')
        assert 'GODZILLA RAMPS,6' in out.read_text(encoding='utf-8-sig')
        w.call('shellx.machines_report_close')
        assert w.state('shellx')['audits'] is None
