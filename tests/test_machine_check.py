"""PAD-1793: Check this machine - each rule on recorded games with one fault planted, and none on clean games."""
import io
import struct
import zipfile

import pytest

from pinball_decryptor.core import flight_record as F
from pinball_decryptor.core import machine_check as C


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return struct.pack('<IBBHII', ms, kind, node, rid, a, b)


def session(start):
    return rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, start)


def text(tag, s):
    out = b''
    for part, i in enumerate(range(0, max(1, len(s)), 8)):
        a, b = struct.unpack('<II', s[i:i + 8].encode().ljust(8, b'\0'))
        out += rec(0, F.TEXT, ord(tag), part, a, b)
    return out


def mark(ms, what, name='', rid=0, a=0, b=0):
    return (text('M' if what != 10 else 'R', name) if name else b'') + rec(ms, F.MARK, what, rid, a, b)


PLAY = [(2, 3), (2, 4), (3, 0)]               # switches hit in every clean game (board, bit), active low
NAMES = {'switch': {(2, 3): 'Left Ramp', (2, 4): 'Pop Bumper', (3, 0): 'Shooter Lane', (3, 1): 'Spinner'},
         'coil': {(3, 0): 'Trough Eject'}}


def game(i, body=b'', length=120000, mods=True, skip=(), held=(), eject_ok=True, ejects=0, title='godzilla_le'):
    """One game's history file: switches in PLAY hit 6 times each (bar *skip*), *held* closed all game."""
    start = 1796000000 + i * 1000
    blob = session(start) + text('E', '/games/%s/game' % title)
    if mods:
        blob += text('G', '%s 1.16' % title)
    bits = 0xffffffffffffffff
    for node in (2, 3):
        b = bits
        for (n, bit) in held:
            if n == node:
                b &= ~(1 << bit)
        blob += rec(5, F.SWSTATE, node, 0, b & 0xffffffff, b >> 32)
    if mods:
        blob += rec(1000, F.MARK, 1, i, start, 0)
    t = 2000
    for k in range(6):
        for key in PLAY:
            if key in skip or key in held:
                continue
            blob += rec(t, F.SWITCH, key[0], key[1], 0) + rec(t + 150, F.SWITCH, key[0], key[1], 1)
            t += 1000
    for k in range(ejects):
        blob += rec(t, F.COIL, 3, 0, 1 | 40 << 8, 30)
        if eject_ok:
            blob += rec(t + 800, F.SWITCH, 3, 0, 0) + rec(t + 1500, F.SWITCH, 3, 0, 1)
        t += 6000
    blob += body + (rec(length, F.MARK, 2, i) if mods else rec(length, F.SWITCH, 2, 9, 1))
    return '%d-%03d.rec' % (start, i), blob


def ev_of(games, **kw):
    files = {'dump/pad_history/' + n: b for n, b in games}
    files.update(kw.pop('files', {}))
    ev = C.evidence_from_files(files, source='test')
    ev.names = kw.pop('names', NAMES)
    return ev


def rules(ev):
    return [f.rule for f in C.check(ev)]


def test_clean_games_give_no_finding():
    ev = ev_of([game(i, ejects=2) for i in range(8)])
    assert C.check(ev) == []
    out = C.run(ev)
    assert out['verdict'] == 'Nothing wrong found.'
    assert out['line'] == "Checked 8 recorded games, all with PAD's modes on."


def test_a_switch_that_stops_is_found_and_named():
    games = [game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)]) for i in range(3)]
    (f,) = C.check(ev_of(games))
    assert (f.rule, f.whose, f.title) == ('switch-dead', 'machine', 'Pop Bumper stopped working')
    assert 'the last 3 games' in f.seen and '5 of 5 games' in f.seen
    assert f.means.startswith('Most likely')
    assert len(f.moments) == 3


def test_two_quiet_games_are_not_enough_and_short_games_do_not_count():
    games = [game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)]) for i in range(2)]
    assert C.check(ev_of(games)) == []
    games = [game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)], length=30000) for i in range(4)]
    assert C.check(ev_of(games)) == []


def test_a_switch_seldom_hit_before_is_not_called_dead():
    games = [game(i, skip=[(2, 4)] if i % 2 else ()) for i in range(6)] + [game(6 + i, skip=[(2, 4)]) for i in
                                                                            range(4)]
    assert C.check(ev_of(games)) == []


def test_a_switch_held_closed_reads_as_stuck_not_dead():
    games = [game(i) for i in range(5)] + [game(5 + i, held=[(2, 3)]) for i in range(2)]
    (f,) = C.check(ev_of(games))
    assert (f.rule, f.title) == ('switch-stuck', 'Left Ramp seems stuck closed')
    assert 'stayed closed through the last 2 games' in f.seen


def test_unnamed_switches_read_by_board_and_bit_and_say_what_was_skipped():
    games = [game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)]) for i in range(3)]
    ev = ev_of(games, names={})
    (f,) = C.check(ev)
    assert f.title == 'The switch on board 2, bit 4 stopped working'
    assert f.seen.startswith('The switch on board 2, bit 4 did not change')
    assert any('no switch names' in s for s in C.skipped(ev))


def test_chatter():
    burst = b''.join(rec(50000 + k * 1000 + j * 2, F.SWITCH, 2, 3, j % 2) for k in range(4) for j in range(6))
    (f,) = C.check(ev_of([game(0, body=burst)]))
    assert (f.rule, f.title) == ('switch-chatter', 'Left Ramp flickers')
    assert f.moments[0]['lines']


def test_a_spinner_is_allowed_to_be_fast():
    burst = b''.join(rec(50000 + k * 1000 + j * 2, F.SWITCH, 3, 1, j % 2) for k in range(4) for j in range(6))
    assert C.check(ev_of([game(0, body=burst)])) == []


def test_trough_eject_with_no_ball_in_the_shooter_lane():
    good = [game(i, ejects=2) for i in range(3)]
    assert C.check(ev_of(good)) == []
    bad = good + [game(3, ejects=3, eject_ok=False)]
    (f,) = C.check(ev_of(bad))
    assert (f.rule, f.whose) == ('eject', 'machine')
    assert f.title == 'The Trough Eject fires but no ball reaches the shooter lane'
    assert '3 of those times' in f.seen
    assert any('Trough Eject' in line for line in f.moments[0]['lines'])


def test_ejects_need_the_names():
    bad = [game(3, ejects=3, eject_ok=False)]
    assert C.check(ev_of(bad, names={})) == []


def test_a_crash_in_pads_mode_library_is_ours_and_names_the_mode():
    body = mark(30000, 8, 'multiball') + rec(40000, F.MARK, 12, 11, 1, 1)
    (f,) = C.check(ev_of([game(0, body=body)]))
    assert (f.rule, f.whose, f.level) == ('crash-ours', 'ours', C.SERIOUS)
    assert 'multiball' in f.title and "PAD's mode library" in f.seen


def test_a_crash_in_the_games_code_is_the_games_and_says_how_to_tell():
    body = rec(40000, F.MARK, 12, 11, 1, 3)
    (f,) = C.check(ev_of([game(0, body=body)]))
    assert (f.rule, f.whose) == ('crash-game', 'game')
    assert "play a game with PAD's modes off" in f.means
    (f,) = C.check(ev_of([game(0, body=body, mods=False)]))
    assert 'modes off' not in f.means


def test_the_crash_record_text_says_more_than_the_mark():
    body = rec(40000, F.MARK, 12, 11, 4, 3)
    crash = ('PAD crash record\nnumber: 4\ntime: 1796000040\nwhen: 2026-12-01 20:00:40\nsummary: SIGSEGV sent by '
             'another program, not a fault; the game was in its own code\n')
    (f,) = C.check(ev_of([game(0, body=body)], files={'dump/pad_crashes/crash-03.txt': crash.encode()}))
    assert (f.rule, f.whose, f.level) == ('crash-sent', 'machine', C.NOTE)


def test_a_crash_record_with_no_game_collected_still_counts():
    crash = ('PAD crash record\nnumber: 2\nwhen: 2026-12-01\nsummary: SIGSEGV (a bad memory access) in PAD\'s mode '
             'library, while the mode frenzy ran\nwhose: PAD\'s mode library (/usr/local/lib/mode.so)\n')
    (f,) = C.check(ev_of([], files={'dump/pad_crashes/crash-01.txt': crash.encode()}))
    assert (f.rule, f.whose) == ('crash-ours', 'ours') and 'frenzy' in f.title


def test_a_fault_only_in_games_with_one_mode_is_put_on_that_mode():
    crash = mark(30000, 8, 'frenzy') + rec(40000, F.MARK, 12, 11, 1, 3)
    plain = mark(30000, 8, 'multiball')
    games = [game(0, body=crash), game(1, body=plain), game(2, body=crash), game(3, body=plain)]
    found = C.check(ev_of(games))
    assert [f.rule for f in found] == ['only-with-mode']
    assert found[0].title == 'A crash only with the mode frenzy'
    assert 'in 2 of 2 games where the mode frenzy ran, and in none of 2 games without it' in found[0].seen


def test_a_hang_in_pads_code_is_ours():
    body = mark(30000, 8, 'frenzy') + rec(40000, F.MARK, 13, 0, 8, 1) + rec(48000, F.MARK, 14, 0, 8, 8000)
    hangs = ('2026-12-01 20:00:40 hang 1: the tick has not run for 5 s\nwhere it is stuck: 0x76e1f2a8 PAD\'s mode '
             'library+0x5f2a8\n')
    (f,) = C.check(ev_of([game(0, body=body)], files={'dump/pad_crashes/hangs.log': hangs.encode()}))
    assert (f.rule, f.whose) == ('hang-ours', 'ours')
    (f,) = C.check(ev_of([game(0, body=body)]))
    assert (f.rule, f.whose) == ('hang', 'game') and 'frenzy' in f.means


def test_a_mode_held_back_in_every_game_is_a_note():
    body = mark(30000, 10, 'frenzy')
    (f,) = C.check(ev_of([game(i, body=body) for i in range(3)]))
    assert (f.rule, f.whose, f.level) == ('refused', 'ours', C.NOTE)


def test_a_board_that_stops_answering():
    body = rec(30000, F.FAULT, 4, 0x10, 1, 0 | 8 << 16) + rec(90000, F.FAULTS, 4, 1, 40, 0)
    (f,) = C.check(ev_of([game(0, body=body)]))
    assert (f.rule, f.whose, f.level) == ('board', 'machine', C.SERIOUS)
    assert f.title == 'Board 4 has trouble talking to the game'
    assert '41 times no answer' in f.seen and 'voltage' in f.means


HEALTH = ('# pad_health 1 start 1796000000 godzilla_le 1.16 cores=4 memtotal=1000000\n'
          's 1796000010 temp=%d wifi=%d drops=0 disk=/dump:%d/500000\n'
          'm 1796000010 calls=600 us=60000 max=%d over=%d refused=0 logs=0 heap=%d name=frenzy\n') * 1


def health(temp=55000, wifi=-50, free=400000, top=900, over=0, heaps=(0, 0, 0), name='frenzy', tops=None):
    out = '# pad_health 1 start 1796000000 godzilla_le 1.16 cores=4 memtotal=1000000\n'
    for i, h in enumerate(heaps):
        out += 's %d temp=%d wifi=%d drops=0 disk=/dump:%d/500000\n' % (1796000010 + i * 10, temp, wifi, free)
        out += 'm %d calls=600 us=60000 max=%d over=%d refused=0 logs=0 heap=%d name=%s\n' % (
            1796000010 + i * 10, tops[i] if tops else top, over, h, name)
    return {'dump/pad_health': out.encode()}


def test_health_numbers_clean():
    assert C.check(ev_of([game(0)], files=health())) == []


def test_a_slow_mode_and_a_mode_keeping_memory():
    assert rules(ev_of([], files=health(top=20000))) == ['mode-slow']
    assert rules(ev_of([], files=health(over=200))) == ['mode-slow']
    assert rules(ev_of([], files=health(heaps=(0, 3 << 20, 6 << 20)))) == ['mode-memory']


def test_attract_recordings_are_not_games():
    # the machine on in attract with PAD's runtime: a recording with no game start (rig proof, PAD-1793)
    def attract(i):
        name, blob = game(i, mods=False, skip=PLAY)
        e = text('E', '/games/godzilla_le/game')
        return name, blob.replace(e, e + text('G', 'godzilla_le 1.16'), 1)
    games = [game(i) for i in range(4)] + [attract(i) for i in range(4, 8)]
    ev = ev_of(games)
    assert [g.played for g in ev.games] == [True] * 4 + [False] * 4
    assert C.games_line(ev) == "Checked 4 recorded games, all with PAD's modes on."
    # silent in the four newest recordings, but those were attract: no dead switches
    assert C.check(ev) == []
    # a recording without PAD's runtime may be a stock game: it counts
    assert C.games_line(ev_of([game(0), game(1, mods=False)])) == (
        "Checked 2 recorded games, 1 with PAD's modes on and 1 without.")


def test_the_ball_trough_coil_is_found_by_its_name():
    def pairs(*coils):
        names = {'coil': {(3, i): n for i, n in enumerate(coils)}, 'switch': {(3, 0): 'Shooter Lane'}}
        return [p[1] for p in C.eject_pairs(names)]
    # every Spike 2 title names it just TROUGH (the sweep found the rule matched none of them)
    assert pairs('TROUGH', 'LOW P/F TROUGH', 'TROUGH LOCK') == ['TROUGH']
    assert pairs('Trough Eject', 'Ball Trough Release') == ['Trough Eject', 'Ball Trough Release']
    # Guardians: Groot's own trough sends no ball to the shooter lane
    assert pairs('TROUGH', 'GROOT-TROUGH EJECT') == ['TROUGH']


def test_trough_pulses_outside_play_or_with_a_ball_waiting_are_not_judged():
    # a game that started, then the trough pulsed again and again with the ball already in the shooter lane
    # (Beatles on the rig), and pulses before the game started (power-on): no eject finding
    def pulsing(i, before=False):
        name, blob = game(i, ejects=1)
        t = 200000
        if before:
            blob = blob.replace(rec(1000, F.MARK, 1, i, 1796000000 + i * 1000, 0),
                                rec(500, F.COIL, 3, 0, 1 | 40 << 8, 30) + rec(900, F.COIL, 3, 0, 1 | 40 << 8, 30) +
                                rec(1000, F.MARK, 1, i, 1796000000 + i * 1000, 0), 1)
        blob += rec(t, F.SWITCH, 3, 0, 0)                     # a ball rolls back into the lane and stays
        for k in range(5):
            blob += rec(t + 1000 + k * 6000, F.COIL, 3, 0, 1 | 40 << 8, 30)
        return name, blob
    assert 'eject' not in rules(ev_of([pulsing(i) for i in range(4)]))
    assert 'eject' not in rules(ev_of([pulsing(i, before=True) for i in range(4)]))


def test_an_emulator_counts_only_long_calls():
    # D&D on a busy rig: one 126 ms call, another sample with three 18-41 ms ones
    ev = ev_of([], files=health(tops=(126076, 41524, 31500)))
    assert rules(ev) == ['mode-slow']
    ev.emulated = True
    assert rules(ev) == []
    assert any('emulator' in t for t in C.skipped(ev))
    ev = ev_of([], files=health(tops=(900, 7999800, 900)))    # the planted 8 s hang in a mode's tick
    ev.emulated = True
    assert rules(ev) == ['mode-slow']


def test_one_slow_call_at_a_busy_moment_is_not_a_slow_mode():
    # the library sweep: one 18 ms call as a clean Godzilla game started, on a busy emulator
    assert rules(ev_of([], files=health(tops=(2072, 18289, 1176)))) == []
    assert rules(ev_of([], files=health(tops=(900, 60000, 900)))) == ['mode-slow']
    f = C.check(ev_of([], files=health(top=20000, name='mode')))[0]
    assert f.title == "PAD's modes are slow" and f.means.startswith("Most likely PAD's modes do too much")


def test_heat_card_and_wifi():
    assert rules(ev_of([], files=health(temp=96000))) == ['heat']
    assert rules(ev_of([], files=health(free=5000))) == ['card-full']
    assert rules(ev_of([], files=health(wifi=-82))) == ['wifi']
    report = b'== card\n/dev/mmcblk0p6   519796   519000   796 100% /dump\n== wifi\nRSSI=-49\n'
    assert rules(ev_of([], files={'report.txt': report})) == ['card-full']


def test_worst_first_and_ours_first_at_a_level():
    body = rec(40000, F.MARK, 12, 11, 1, 1) + rec(30000, F.FAULT, 4, 0x10, 1, 0)
    found = C.check(ev_of([game(0, body=body)], files=health(wifi=-82)))
    assert [(f.level, f.whose) for f in found] == [(3, 'ours'), (2, 'machine'), (1, 'machine')]


def test_a_logs_zip_reads(tmp_path):
    name, blob = game(0, body=rec(40000, F.MARK, 12, 11, 1, 1))
    path = tmp_path / 'logs.zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('README.txt', 'x')
        z.writestr('dump/pad_history/' + name, blob)
        for k, v in health(temp=96000).items():
            z.writestr(k, v)
    ev = C.evidence_from_zip(str(path), names_for=lambda title: NAMES if title == 'godzilla_le' else {})
    assert ev.names == NAMES and len(ev.games) == 1
    assert rules(ev) == ['crash-ours', 'heat']


def test_not_a_logs_zip(tmp_path):
    p = tmp_path / 'x.zip'
    p.write_bytes(b'nope')
    try:
        C.evidence_from_zip(str(p))
    except C.CheckError as e:
        assert 'not a logs zip' in str(e)
    else:
        raise AssertionError('no error')


def test_findings_are_plain_and_never_certain():
    body = rec(40000, F.MARK, 12, 11, 1, 3) + rec(30000, F.FAULT, 4, 0x10, 1, 0)
    ours = text('M', 'kaiju_rush') + rec(5000, F.MARK, 8, 1) + rec(40000, F.MARK, 12, 11, 1, 1)
    games = ([game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)], body=body) for i in range(3)]
             + [game(8 + i, skip=[(2, 4)], body=ours) for i in range(2)])
    found = C.check(ev_of(games, files=health(temp=96000, wifi=-82, top=20000)))
    assert {'crash-ours', 'crash-game', 'switch-dead', 'heat', 'wifi'} <= {f.rule for f in found}
    for f in found:
        assert f.means.startswith(('Most likely', 'The game may', 'Free some'))
        for s in (f.title, f.seen, f.means):
            assert ';' not in s and 'see the' not in s.lower() and 'as the rows' not in s
    lines = [ln for f in found if f.rule == 'crash-ours' for m in f.moments for ln in m['lines']]
    assert any(ln.endswith("crash (signal 11, in PAD's mode library)") for ln in lines)


# ---- marking games by their mods, and playing one game with PAD's modes off -------------------------------------

def test_each_game_says_which_mods_it_ran():
    on = game(0, body=text('M', 'kaiju_rush') + rec(5000, F.MARK, 8, 1))
    off = game(1, mods=False)
    ev = ev_of([on, off])
    labels = {g.name: C._when(ev, g) for g in ev.games}
    assert any(v.endswith('(with kaiju_rush)') for v in labels.values())
    assert any(v.endswith("(PAD's modes off)") for v in labels.values())
    assert C.games_line(ev) == "Checked 2 recorded games, 1 with PAD's modes on and 1 without."


class _Card:
    """A stand-in machine: *modes* says whether the card has mode.so; *taken* whether the game took the note."""

    def __init__(self, modes=True, taken=True):
        self.modes, self.taken, self.scripts, self.restarts = modes, taken, [], 0

    def sh(self, script, timeout=60, check=True):
        self.scripts.append(script)
        if 'NO_MODES' in script:
            return 0, 'FLAGGED\n' if self.modes else 'NO_MODES\n'
        return 0, 'TAKEN\n' if self.taken else 'LEFT\n'

    def restart_game(self):
        self.restarts += 1
        return 'RESTARTED'


def test_play_one_game_with_the_modes_off():
    from pinball_decryptor.core import machine_care as care
    m = _Card()
    assert care.play_stock_once(m) == 'RESTARTED' and m.restarts == 1
    assert care.STOCK_ONCE in m.scripts[0]
    with pytest.raises(care.CareError, match='already the stock game'):
        care.play_stock_once(_Card(modes=False))
    old = _Card(taken=False)
    with pytest.raises(care.CareError, match='older PAD'):
        care.play_stock_once(old)
    assert old.restarts == 1 and 'rm -f ' + care.STOCK_ONCE in old.scripts[-1]


def test_the_runtime_plays_the_stock_game_once():
    """The mode runtime deletes the note before it arms anything, and returns without hooking."""
    from pathlib import Path
    from pinball_decryptor.core import machine_care as care
    src = (Path(__file__).parents[1] / 'tools/spike2_emu/modes/sdk/pad_mode_runtime.c').read_text(encoding='utf-8')
    assert '#define STOCK_ONCE "%s"' % care.STOCK_ONCE in src
    start = src.index('static void pad_mode_start(void)')
    body = src[start:src.index('\n}\n', start)]
    k = body.index('unlink(STOCK_ONCE) == 0')
    assert k < body.index('cr_arm();') < body.index('port_gate()')
    assert body[k:].index('return;') < body[k:].index('cr_arm();')


# ---- the Network tab ------------------------------------------------------------------------------------------

def test_the_network_tab_checks_a_zip_and_the_collected_games(tmp_path, monkeypatch):
    import time
    from pinball_decryptor.core import machine_health as mh
    from tests.test_machine_screen import _ready
    from tests.webui_harness import web_app
    monkeypatch.setattr(mh, 'rig_runs', lambda: [])
    monkeypatch.setattr(mh, 'names_for_title', lambda title, runs=None: NAMES)
    name, blob = game(0, body=rec(40000, F.MARK, 12, 11, 1, 1))
    path = tmp_path / 'logs.zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('dump/pad_history/' + name, blob)

    def wait(w):
        for _ in range(300):
            w.drain()
            c = w.state('network').get('check') or {}
            if not c.get('busy') and (c.get('line') or c.get('error')):
                return c
            time.sleep(0.02)
        raise AssertionError(w.state('network').get('check'))

    with web_app(tmp_path, mfr='stern') as w:
        _ready(w, tmp_path, monkeypatch)
        assert w.call('network.check_zip', str(path))
        c = wait(w)
        st = w.state('network')
        assert st['check_open'] and st['check_target'] == 'zip'
        assert [f['rule'] for f in c['findings']] == ['crash-ours'] and c['verdict'] == "PAD's software: 1 finding."
        monkeypatch.setattr(C, 'evidence_from_history', lambda mid, names_for=None: C.Evidence())
        assert w.call('network.open_check', 'history')
        c = wait(w)
        assert c['error'] == 'There are no recorded games to check yet.'
        assert w.call('network.close_check')
        w.drain()
        assert not w.state('network')['check_open']


def test_the_check_and_its_ways_in_are_there():
    from pathlib import Path
    web = Path(C.__file__).parents[1] / 'webui'
    js = (web / 'static/js/tabs/machine_check.js').read_text(encoding='utf-8')
    assert 'network.close_check' in js and 'network.play_stock_once' in js and 'title=""' not in js
    assert 'network.open_check' in (web / 'static/js/tabs/machine_health.js').read_text(encoding='utf-8')
    net = (web / 'static/js/tabs/network.js').read_text(encoding='utf-8')
    assert 'MachineCheck' in net and 'network.play_stock_once' in net
    shell = (web / 'static/js/shell.js').read_text(encoding='utf-8')
    assert '"shellx.machines_go_" + page' in shell and 'goMachine("check", ' in shell
