"""PAD-2568: Machine check on a Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American or Dutch Pinball machine:
the same rules over the games made from its input trace and its own crash log, and never "OK" for what it does not keep.
The scripts that run on the machine run here for real (test_pad2490_trace_history.Shell)."""
import os
import types

import pytest

from pinball_decryptor.core import machine_care as C, machine_check as M, trace_record as TR
from pinball_decryptor.webui.tabs import network as N
from tests.test_pad2490_trace_history import BOF, MAKERS, T0, a_game, machine, pytestmark, store  # noqa: F401
from tests.test_pad2294_motion import STATIC, read

#: where each maker's runtime writes its crash log
CRASH_LOG = {'jjp': 'jjpe/temp', 'spooky': 'game/logs', 'ap': 'game/code/pad', 'dp': 'home/dp/game/1.15/pad/vm', 'bof': BOF,
             'pb': 'game/queen/pad/vm'}
START = '[start] 2026-12-24 18:00:01 Godfather ? pid 900, start 1\n'
CRASH = ('[crash] 2026-12-24 18:20:09 Godfather ? pid 900: SIGSEGV (a bad memory access), up 1208 s\n'
         '  a fault in the game: address 0x10, at 0x5566 (%s)\n  last switch edges: 1200 +20 1240 -20\n')
STATUS = {'jjp': 'nm yes:Home:2437 MHz:64\ndisk / 9000000 30000000\ndisk /jjpe/perm 190000 200000\n',
          'spooky': 'disk /game 9000000 30000000\n'}
PLAY = ((20, 21),) * 5


def told(m, text, name='pad_crash.log'):
    folder = os.path.join(m.root, *CRASH_LOG[m._care_kind].split('/'))
    os.makedirs(folder, exist_ok=True)
    m.put(os.path.join(folder, name), text)


def games_of(kind, n=8, dead=(), shots=PLAY, **kw):
    """*n* games; the newest three without the shots of *dead*."""
    return [a_game(kind, i + 1, T0 + i * 100, ms=100000 * (i + 1),
                   shots=tuple(tuple(s for s in g if i < n - 3 or s not in dead) for g in shots), **kw) for i in range(n)]


def burst(sw, ms):
    return ''.join('[sw] %d ms %s%d\n' % (ms + 2 * i, '+-'[i % 2], sw) for i in range(6))


def checked(m, monkeypatch):
    real = C._sh
    said = STATUS.get(m._care_kind, 'disk / 9000000 30000000\n')
    monkeypatch.setattr(C, '_sh', lambda mm, script, timeout=60: said if script == C.PROFILES[m._care_kind]['status']
                        else real(mm, script, timeout))
    ev = M.evidence_from_machine(m, 'mid')
    out = M.run(ev)
    return ev, out, {r['id']: r for r in out['checks']}


def text_of(out):
    return repr([out['line'], out['verdict'], out['findings'], out['skipped'], out['checks']])


def test_a_clean_machine_is_ok_only_for_what_it_keeps(machine, monkeypatch):    # noqa: F811
    machine.add(*games_of(machine._care_kind))
    told(machine, START)
    ev, out, rows = checked(machine, monkeypatch)
    kind = machine._care_kind
    assert ev.maker == kind and out['findings'] == [] and out['line'] == 'Checked 8 recorded games.'
    ok = {k for k, r in rows.items() if r['state'] == 'ok'}
    assert ok == {'crashes', 'switches', 'numbers'} | ({'chatter'} if kind == 'jjp' else set())
    assert {r['state'] for k, r in rows.items() if k not in ok} == {'skip'}
    assert all(r['words'].startswith('Not checked: ') for r in rows.values() if r['state'] == 'skip')
    assert rows['numbers']['words'] == ('OK, but no reading for heat' if kind == 'jjp'
                                        else 'OK, but no reading for heat or Wi-Fi')
    assert not any(w in text_of(out) for w in ('node', 'emulator', ' card', 'bit '))


def test_a_switch_that_died_is_found_and_named(machine, monkeypatch):           # noqa: F811
    kind = machine._care_kind
    machine.add(*games_of(kind, dead=(21,)))
    ev, out, rows = checked(machine, monkeypatch)
    f, = out['findings']
    name = ev.names.get('switch', {}).get(TR.place(21)) or 'Switch 21'
    assert f['rule'] == 'switch-dead' and f['title'] == name[:1].upper() + name[1:] + ' stopped working'
    assert (rows['switches']['state'], rows['switches']['words']) == ('bad', 'Needs fixing')
    if kind == 'jjp':
        assert name == 'Ramp Made'
    assert 'bit' not in text_of(out) and 'board 8' not in text_of(out)


def test_no_crash_log_is_not_ok(machine, monkeypatch):                          # noqa: F811
    machine.add(*games_of(machine._care_kind))
    _ev, _out, rows = checked(machine, monkeypatch)
    assert (rows['crashes']['state'], rows['crashes']['words']) == ('skip', "Not checked: needs the machine's crash log")


def test_the_crash_log_says_whose_it_was(machine, monkeypatch):                 # noqa: F811
    machine.add(*games_of(machine._care_kind))
    told(machine, START + CRASH % '_ZN4Ball4tickEv+0x10', 'pad_crash.log.1')
    told(machine, START + CRASH % 'libjjpmodes.so, ?+0x10' + CRASH % '?+0')
    ev, out, rows = checked(machine, monkeypatch)
    assert [c['whose'] for c in ev.crashes] == ["the game's own code", "PAD's mode library", '']      # .1 is older
    got = {f['title']: f for f in out['findings']}
    assert set(got) == {"The game crashed in PAD's software", 'The game crashed in its own code', 'The game crashed'}
    assert got['The game crashed']['seen'] == 'The game crashed 1 time in code its crash log could not name.'
    assert '2026-12-24 18:20:09' in repr(got['The game crashed']['moments'])
    assert rows['crashes']['state'] == 'bad'
    assert out['line'] == 'Checked 8 recorded games, and 3 crash records.'


def test_a_machine_that_does_not_say_what_it_is_still_has_its_games_checked(machine, store, monkeypatch):  # noqa: F811
    from pinball_decryptor.core import machine_history, machine_screen
    kind = machine._care_kind
    machine.add(*games_of(kind, dead=(21,)))
    machine_history.collect(machine, mid='m1')

    def gone(*_a, **_k):
        raise OSError('the machine is off')
    monkeypatch.setattr(C, 'kind', gone)
    monkeypatch.setattr(machine_history, 'collect', gone)
    monkeypatch.setattr(machine_screen, '_bytes_of', lambda *_a: b'')
    ev = M.evidence_from_machine(machine, 'm1')
    assert ev.maker == kind and "Couldn't collect" in ev.note
    assert 'switch-dead' in [f['rule'] for f in M.run(ev)['findings']]


def test_a_stop_from_outside_is_no_fault():
    log = '[crash] 2026-12-24 18:20:09 dune pid 9: SIGABRT (it stopped itself), up 60 s\n  sent by another program, pid 7\n'
    out = M.run(M.evidence_from_files({'x/pad_crash.log': log.encode()}))
    assert [f['rule'] for f in out['findings']] == ['crash-sent']


def test_saved_logs_check_like_the_machine(machine, store):                     # noqa: F811
    kind = machine._care_kind
    machine.add(*games_of(kind, dead=(21,)))
    told(machine, START + CRASH % 'game+0x1')
    dest = str(store / 'logs.zip')
    C.grab_logs(machine, dest)
    ev = M.evidence_from_zip(dest, lambda title: pytest.fail('Stern names asked for'))
    out = M.run(ev)
    assert ev.maker == kind and ev.crash_log and len(ev.crashes) == 1
    assert [f['rule'] for f in out['findings'] if f['rule'].startswith('switch')] == ['switch-dead']


def _flicker(kind, sw, name, named=True):
    games = [a_game(kind, 1, T0, shots=PLAY).replace('9=1.2.LEFT LANE', '9=1.2.' + name)]
    at = games[0].index('[sw] 103000')
    games[0] = games[0][:at] + ''.join(burst(sw, 101000 + 300 * i) for i in range(5)) + games[0][at:]
    data, _ = TR.split(''.join(games).encode(), False)
    ev = M.evidence_from_files({'dump/pad_history/' + n: d for n, d in data})
    return M.run(M._with_names(ev, None) if named else ev)


def test_a_flicker_shows_only_where_the_recording_is_fine_enough():
    assert [f['title'] for f in _flicker('jjp', 9, 'LEFT LANE')['findings']] == ['LEFT LANE flickers']
    assert "LEFT LANE closed" in repr(_flicker('jjp', 9, 'LEFT LANE')['findings'][0]['moments'])
    assert _flicker('jjp', 9, 'Left Flipper Switch Upper')['findings'] == []    # a good button's own bounce
    nameless = _flicker('jjp', 9, 'LEFT LANE', named=False)                    # it may be a flipper button
    row = next(r for r in nameless['checks'] if r['id'] == 'chatter')
    assert nameless['findings'] == [] and row['state'] == 'skip'
    for kind in sorted(set(MAKERS) - {'jjp'}):
        out = _flicker(kind, 9, 'LEFT LANE')
        row = next(r for r in out['checks'] if r['id'] == 'chatter')
        assert row['state'] == 'skip' and out['findings'] == []


def test_free_space_is_the_games_drive_and_a_small_one_goes_by_its_share():
    df = '/dev/sda1 900 900 0 100%% /\n/dev/sda2 1000000 %d %d 50%% /game\n'
    full = lambda maker, report: [f.title for f in M.rule_machine_numbers(M.Evidence(maker=maker, report=report))]  # noqa: E731
    assert full('spooky', df % (500000, 500000)) == [] and full('ap', df % (999000, 1000)) == ['The drive is nearly full']
    assert full('jjp', 'disk /jjpe/perm 15000 60000\n') == [] and full('jjp', 'disk / 15000 30000000\n')
    assert full('jjp', 'nm yes:My\\:Net:2437 MHz:30\n') == ['Weak Wi-Fi'] and full('jjp', 'nm yes:Net:5180 MHz:80\n') == []


def _tab(maker, address='192.168.4.90', state=None, monkeypatch=None):
    from pinball_decryptor.core import machine_history
    said = {'address': address, 'machine_game': 'Godfather'}
    monkeypatch.setattr(machine_history, 'state', lambda mid: state or {})
    return types.SimpleNamespace(mfr=types.SimpleNamespace(key=maker), get=said.get,
                                 _health_choices=lambda: ([{'id': 'rig:1', 'label': 'Emulator rig 1 (x)'}], ['run']))


def test_the_page_offers_the_machine_and_no_stern_emulator(monkeypatch):
    for kind in MAKERS:
        choices, runs, maker = N.NetworkTab._check_choices(_tab(kind, monkeypatch=monkeypatch))
        assert [c['id'] for c in choices] == ['machine', 'history'] and runs == [] and maker == kind
    choices, runs, maker = N.NetworkTab._check_choices(_tab('stern', monkeypatch=monkeypatch))
    assert [c['id'] for c in choices] == ['rig:1', 'history'] and runs and maker == ''
    # another maker's machine picked on Stern's page
    assert N.NetworkTab._check_choices(_tab('stern', state={'maker': 'pb'}, monkeypatch=monkeypatch))[2] == 'pb'


def test_who_is_offered_the_check():
    assert all(M.offered(k) for k in list(MAKERS) + ['stern'])
    assert not any(M.offered(k) for k in ('cgc', 'pedretti', 'williams', ''))
    assert [r['id'] for r in M.waiting('jjp')] == [r['id'] for r in M.waiting()]
    assert set(M.NOT_KEPT) < {c[0] for c in M.CHECKS}


def test_the_pages_open_it_for_every_maker_that_records():
    tab, page = read(STATIC / 'js' / 'tabs' / 'network.js'), read(STATIC / 'js' / 'tabs' / 'machine_check.js')
    assert 'traced ? null : html`<${Button} disabled=${n.running || !n.address} onClick=${() => call("network.open_check"' not in tab
    card = read(STATIC / 'js' / 'tabs' / 'machine_health.js')
    assert 'n.health_offered ? html`<${HealthCard}' in tab and 'stern || n.check_offered ? html`' in card      # PAD-2573: one card
    assert 'n.address && !n.check_maker ?' in page                              # the stock game: Stern's only
    shell = read(STATIC / 'js' / 'shell.js')
    assert 'cls="mach-health-open"' in shell and 'MACH_HEALTH_MAKERS.includes(' in shell
