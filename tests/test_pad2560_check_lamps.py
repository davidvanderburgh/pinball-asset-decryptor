"""PAD-2560: Machine check names every check it ran, and the page lights them in turn, a failed one flashing red."""
import re
import time
import zipfile

from pinball_decryptor.core import machine_check as C
from tests.test_machine_check import F, NAMES, PLAY, ev_of, game, health, rec
from tests.test_pad2294_motion import STATIC, read
from tests.test_pad2471_shell_motion import node, run

CSS = read(STATIC / "css" / "tabs" / "network.css")
PAGE = read(STATIC / "js" / "tabs" / "machine_check.js")


def rows(ev):
    return {r['id']: r for r in C.run(ev)['checks']}


def states(ev):
    return {k: r['state'] for k, r in rows(ev).items()}


def test_every_rule_is_a_named_check_and_starts_dark():
    dark = C.waiting()
    assert len({r['id'] for r in dark}) == len({r['label'] for r in dark}) == len(C.CHECKS) == 10
    assert {r['state'] for r in dark} == {'wait'}
    rules = {f for n, f in vars(C).items() if n.startswith('rule_')}
    assert {c[2] for c in C.CHECKS} == rules


def test_rows_come_one_by_one_in_order():
    seen = []
    ev = ev_of([game(i, ejects=2) for i in range(8)], files=health())
    out = C.run(ev, seen.append)
    assert [r['id'] for r in seen] == [r['id'] for r in C.waiting()] and seen == out['checks']


def test_clean_games_are_ok_and_what_could_not_be_checked_says_so():
    got = rows(ev_of([game(i, ejects=2) for i in range(8)], files=health()))
    assert got.pop('with-mode') == {'id': 'with-mode', 'label': 'Faults that follow one mode', 'state': 'skip',
                                    'words': "Not checked: none of PAD's modes was started"}
    assert {r['state'] for r in got.values()} == {'ok'} and {r['words'] for r in got.values()} == {'OK'}


def test_a_failed_check_and_a_note():
    fault = rec(30000, F.FAULT, 4, 0x10, 1, 0) + rec(31000, F.FAULT, 4, 0x10, 1, 0)
    games = [game(i) for i in range(5)] + [game(5 + i, skip=[(2, 4)], body=fault) for i in range(3)]
    got = rows(ev_of(games, files=health(wifi=-82)))
    assert (got['switches']['state'], got['switches']['words']) == ('bad', 'Needs fixing')
    assert got['boards']['state'] == 'bad' and got['crashes']['state'] == 'ok'
    assert (got['numbers']['state'], got['numbers']['words']) == ('note', 'A note')


def test_a_check_with_nothing_to_look_at_is_never_ok():
    assert set(states(C.Evidence()).values()) == {'skip'}
    few = states(ev_of([game(0)], names={}))
    assert {k for k, s in few.items() if s == 'skip'} == {'with-mode', 'mode-cost', 'refused', 'switches', 'ejects', 'numbers'}
    stock = states(ev_of([game(i, mods=False) for i in range(8)]))
    assert stock['refused'] == stock['ejects'] == 'skip' and stock['switches'] == 'ok'
    short = states(ev_of([game(i, length=30000) for i in range(8)]))
    assert short['switches'] == 'skip'


def test_enough_games_to_judge_is_what_the_rules_need():
    """One game fewer than the check asks for never gives a finding; with that many it can."""
    def held(n):
        return ev_of([game(i) for i in range(3)] + [game(3 + i, held=[(2, 4)]) for i in range(n - 3)])
    assert (states(held(4))['switches'], states(held(5))['switches']) == ('skip', 'bad')


def test_a_report_without_heat_says_heat_was_not_read():
    report = b'== card\n/dev/mmcblk0p6   519796   19000   500796 4% /dump\n== wifi\nRSSI=-49\n'
    got = rows(ev_of([game(0)], files={'report.txt': report}))['numbers']
    assert (got['state'], got['words']) == ('ok', 'OK, but no reading for heat')


def test_a_finding_shows_even_where_the_check_was_short_of_games():
    got = rows(ev_of([], files=health(temp=96000)))
    assert got['numbers']['state'] == 'bad' and got['crashes']['state'] == 'skip'


# ---- the worker -----------------------------------------------------------------------------------------------

def test_the_worker_posts_each_row_and_a_new_run_starts_dark(tmp_path, monkeypatch):
    from pinball_decryptor.core import machine_health as mh
    from tests.test_machine_screen import _ready
    from tests.webui_harness import web_app
    monkeypatch.setattr(mh, 'rig_runs', lambda: [])
    monkeypatch.setattr(mh, 'names_for_title', lambda title, runs=None: NAMES)
    path = tmp_path / 'logs.zip'
    with zipfile.ZipFile(path, 'w') as z:
        for name, blob in [game(i) for i in range(5)] + [game(5 + i, skip=PLAY[1:2]) for i in range(3)]:
            z.writestr('dump/pad_history/' + name, blob)
    with web_app(tmp_path, mfr='stern') as w:
        _ready(w, tmp_path, monkeypatch)
        tab = next(t for t in w.window.tabs if getattr(t, 'ns', '') == 'network')
        shown, put = [], tab.set

        def spy(**kw):
            if 'check' in kw:
                shown.append(kw['check'])
            return put(**kw)
        monkeypatch.setattr(tab, 'set', spy)

        def check(call, *args):
            shown.clear()
            assert w.call(call, *args)
            for _ in range(500):
                w.drain()
                if shown and not shown[-1].get('busy') and (shown[-1].get('line') or shown[-1].get('error')):
                    return [c for c in shown if 'checks' in c]
                time.sleep(0.02)
            raise AssertionError(shown[-1:])
        first = check('network.check_zip', str(path))
        lit = [sum(r['state'] != 'wait' for r in c['checks']) for c in first]
        assert lit == list(range(11)) + [10]
        assert first[-1]['checks'] == first[-2]['checks'] and len({c['run'] for c in first}) == 1
        assert {r['id'] for r in first[-1]['checks'] if r['state'] == 'bad'} == {'switches'}
        again = check('network.check_zip', str(path))
        assert again[0]['run'] != first[0]['run'] and {r['state'] for r in again[0]['checks']} == {'wait'}
        monkeypatch.setattr(C, 'evidence_from_history', lambda mid, names_for=None: C.Evidence())
        none = check('network.open_check', 'history')
        assert none[-1]['error'] and none[-1]['checks'] == []
        assert not any(r['state'] != 'wait' for c in none for r in c['checks'])


# ---- the page -------------------------------------------------------------------------------------------------

@node
def test_lamps_take_turns():
    out = run({"L": "lamp.js"}, """
const row = (id, state) => ({ id, state });
const dark = L.lampTurns(null, 1, [row("a", "wait"), row("b", "wait")], 1000);
const all = L.lampTurns(dark, 1, [row("a", "ok"), row("b", "bad"), row("c", "skip")], 1000);
const later = L.lampTurns(all, 1, [row("a", "ok"), row("b", "bad"), row("c", "skip"), row("d", "ok")], 5000);
const anew = L.lampTurns(later, 2, [row("a", "ok")], 6000);
console.log(JSON.stringify({ step: L.LAMP_STEP, dark, all, later, anew,
  waits: L.lampDelay(1220, 1000), under: L.lampDelay(1000, 1300), over: L.lampDelay(1000, 9000) }));
""")
    s = out['step']
    assert out['dark'] == {'run': 1, 'at': {}}
    assert out['all']['at'] == {'a': 1000, 'b': 1000 + s, 'c': 1000 + 2 * s}
    assert out['later']['at'] == dict(out['all']['at'], d=5000)          # those lit keep their turn
    assert out['anew'] == {'run': 2, 'at': {'a': 6000}}
    assert (out['waits'], out['under'], out['over']) == (220, -300, None)


@node
def test_a_lamps_own_animation_is_over_when_a_redraw_says_so():
    shows = int(re.search(r"LAMP_SHOWS = (\d+)", read(STATIC / "js" / "core" / "lamp.js"))[1])
    slow = int(re.search(r"--dur-slow: (\d+)ms", read(STATIC / "css" / "app.css"))[1])
    each, times = re.search(r"mc-flash calc\(var\(--dur-slow\) \* ([\d.]+)\) linear var\(--turn\) (\d) backwards", CSS).groups()
    assert times == '3' and float(each) * slow * 3 <= shows
    assert float(each) * slow > 334                                      # never more than three flashes a second


def test_the_failed_row_is_red_and_the_words_say_it_too():
    assert re.search(r"\.mc-check\.mc-is-bad \{ --lamp: var\(--err\); \}", CSS)
    for state in ("ok", "note", "bad", "wait", "skip"):
        assert ".mc-check.mc-is-" + state in CSS
    assert "${r.words}" in PAGE and "lampTurns(" in PAGE
