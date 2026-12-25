"""PAD-2341: play statistics - shots made and missed, game and ball lengths, scores, from the recorded games."""
import json
import os
import struct
import time

import pytest

from pinball_decryptor.core import flight_record as F
from pinball_decryptor.core import game_timeline as T
from pinball_decryptor.core import machine_history as MH
from pinball_decryptor.core import play_stats as P

START = 1796176100
NAMES = {(8, 1): 'Left Ramp Enter', (8, 2): 'Left Ramp Exit', (8, 3): 'Left Orbit Spinner', (8, 4): 'Center Scoop',
         (9, 1): 'Left Slingshot', (9, 2): 'Right Outlane', (9, 3): 'Left Flipper EOS'}
ENTER, MADE, SPIN, SCOOP, SLING, EOS = (8, 1), (8, 2), (8, 3), (8, 4), (9, 1), (9, 3)


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return struct.pack('<IBBHII', ms, kind, node, rid, a, b)


def head(kind=F.SESSION, start=START, title='godzilla_le'):
    out = rec(0, kind, F.FORMAT, 0, F.MAGIC, start)
    path = '/games/%s/game' % title
    for i in range(0, len(path), 8):
        a, b = struct.unpack('<II', path[i:i + 8].encode().ljust(8, b'\0'))
        out += rec(0, F.TEXT, ord('E'), i // 8, a, b)
    return out


def hit(at, *times):
    """The switch closes (low, no switch map) at each time and opens 20 ms on."""
    return b''.join(rec(t, F.SWITCH, at[0], at[1], 0) + rec(t + 20, F.SWITCH, at[0], at[1], 1) for t in times)


def mark(ms, what, a=0):
    return rec(ms, F.MARK, what, 0, a, ms)


def game(lo, body, hi=None, scores=(1000,), ball_ends=((1, 60000),), unix=None):
    out = mark(lo, F.MARK_GAME_START, unix or START + lo // 1000) + mark(lo + 10, F.MARK_BALL_START, 1) + body
    for player, ms in ball_ends:
        out += mark(ms, F.MARK_BALL_END, player)
    for i, v in enumerate(scores):
        out += rec(hi or lo + 1, F.SCORE, i + 1, 0, v & 0xffffffff, v >> 32)
    return out + (mark(hi, F.MARK_GAME_OVER) if hi else b'')


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(MH, 'root', lambda: str(tmp_path))
    monkeypatch.setattr(P, 'switch_names', lambda title: dict(NAMES))
    d = tmp_path / 'id-test'
    d.mkdir()

    def put(blob, start=START, n=1):
        name = '%d-%03d.rec' % (start, n)
        (d / name).write_bytes(blob)
        return name
    put.dir = d
    return put


def shot(page, name):
    return next(s for s in page['shots'] if s['name'] == name)


# ---- which switches are shots -----------------------------------------------------------------------------------

def test_an_entrance_and_an_exit_make_one_shot_and_the_rest_cannot_be_missed():
    shots = {s['name']: s for s in P.shot_map(NAMES)}
    assert set(shots) == {'Left Ramp', 'Left Orbit Spinner', 'Center Scoop'}       # no sling, outlane or EOS
    assert (shots['Left Ramp']['enter'], shots['Left Ramp']['made']) == (ENTER, MADE)
    assert shots['Center Scoop']['enter'] is None and shots['Left Orbit Spinner']['spinner']


def test_every_shipped_title_has_shots_with_names_of_their_own():
    titles = P._shipped()
    assert len(titles) > 30
    for title in titles:
        shots = P.shot_map(P.switch_names(title))
        assert len(shots) >= 5, title
        assert len({s['name'] for s in shots}) == len(shots), title
        used = [k for s in shots for k in (s['made'], s['enter']) if k]
        assert len(set(used)) == len(used), title                                  # no switch in two shots


# ---- counting ---------------------------------------------------------------------------------------------------

def test_a_bouncing_switch_is_one_visit():
    assert P.visits([100, 500, 1400, 2400, 2500]) == [(100, 1400), (2400, 2500)]


@pytest.mark.parametrize('enter, made, missed', [
    ([1000], [2000], 0),                 # up the ramp
    ([1000], [], 1),                     # not far enough
    ([1000], [4500], 1),                 # made far too late: another ball
    ([1000, 3000], [4500], 1),           # a miss, then a hit straight after it
    ([1000, 2100], [2000, 3100], 0),     # two balls up one ramp
    ([2000], [1500], 0),                 # round the loop backwards: made first, out by the entrance
    ([5000], [1500], 1),                 # that ball was long gone
])
def test_entrances_and_made_visits_are_matched_one_to_one(enter, made, missed):
    assert len(P.match(P.visits(enter), P.visits(made))) == missed


def test_a_machines_games_add_up(store):
    ball = hit(ENTER, 5000) + hit(MADE, 6000) + hit(ENTER, 20000) + hit(SCOOP, 30000, 30300) + hit(SLING, 31000)
    ball += hit(SPIN, *range(40000, 41000, 100)) + hit(EOS, 45000)
    name = store(head() + hit(SCOOP, 100) + game(1000, ball, hi=91000, scores=(5000000000, 7),
                                                 ball_ends=((1, 61000), (2, 91000))))
    page = P.page_state('id-test')
    ramp, scoop, spin = shot(page, 'Left Ramp'), shot(page, 'Center Scoop'), shot(page, 'Left Orbit Spinner')
    assert (ramp['made'], ramp['missed'], ramp['rate']) == (1, 1, 50)
    assert (scoop['made'], scoop['missed'], scoop['rate']) == (1, None, None)      # the hit before the game is out
    assert (spin['made'], spin['spins']) == (1, 10)
    assert (page['games'], page['unfinished'], page['balls'], page['game_s']) == (1, 0, 2, 90)
    assert page['ball_s'] == pytest.approx((59.99 + 30) / 2) and page['best'] == 5000000000
    (g,) = page['trend']
    assert g['scores'] == [5000000000, 7] and g['file'] == name
    assert 'Left Slingshot' in [h['name'] for h in page['hits']]                   # on the picture, not a shot
    assert not [h for h in page['hits'] if 'EOS' in h['name'].upper()]


def test_a_game_cut_short_counts_its_shots_but_not_its_length(store):
    store(head() + game(1000, hit(MADE, 5000), hi=61000))
    store(head(start=START + 500) + game(1000, hit(MADE, 5000), ball_ends=()) + rec(9000, F.SWITCH, 1, 1, 1),
          START + 500)
    page = P.page_state('id-test')
    assert (page['games'], page['unfinished'], page['game_s']) == (2, 1, 60)
    assert shot(page, 'Left Ramp')['made'] == 2


def test_a_game_split_over_two_files_is_one_game(store):
    whole = head() + game(1000, hit(ENTER, 5000), ball_ends=())
    store(whole)
    store(head(F.SESSION_CONT) + hit(MADE, 6000) + mark(60000, F.MARK_BALL_END, 1) + mark(61000, F.MARK_GAME_OVER),
          START + 5, 2)
    page = P.page_state('id-test')
    assert (page['games'], page['unfinished'], page['game_s']) == (1, 0, 60)
    assert (shot(page, 'Left Ramp')['made'], shot(page, 'Left Ramp')['missed']) == (1, 0)


def test_many_games_of_one_run_each_open_their_own(store, monkeypatch):
    """The machine keeps one file a game; a later one carries the same run on."""
    first = store(head() + game(1000, hit(MADE, 5000), hi=61000))
    second = store(head(F.SESSION_CONT) + game(101000, hit(MADE, 105000, 109000), hi=171000,
                                               ball_ends=((1, 161000),)), START + 101, 2)
    page = P.page_state('id-test')
    assert [g['file'] for g in page['trend']] == [first, second]
    b = T.from_history('id-test', second, str(store.dir))
    found = T.games(b)
    key = T.key_of_file(found, second)
    assert next(g for g in found if g['key'] == key)['started'] == START + 101
    assert T.key_of_file([], second) == '' and T.key_of_file(found, 'x.zip') == ''


def test_without_switch_names_every_switch_is_listed_by_its_board(store, monkeypatch):
    monkeypatch.setattr(P, 'switch_names', lambda title: {})
    store(head(title='newgame_le') + game(1000, hit(ENTER, 5000), hi=61000))
    page = P.page_state('id-test')
    (s,) = page['shots']
    assert not page['named'] and s['made'] == 1 and s['missed'] is None and s['name'].endswith('bit 1')


def test_a_months_games_and_the_last_ten(store):
    for i in range(12):
        at = START + i * 86400 * 5
        store(head(start=at) + game(1000, hit(MADE, 5000), hi=61000, unix=at), at)
    now = START + 11 * 86400 * 5 + 60
    assert P.page_state('id-test', now=now)['games'] == 12
    assert P.page_state('id-test', span='ten', now=now)['games'] == 10
    assert P.page_state('id-test', span='month', now=now)['games'] == 6


def test_two_titles_on_one_machine_are_kept_apart(store):
    store(head() + game(1000, b'', hi=61000))
    store(head(start=START + 900, title='jaws_le') + game(1000, b'', hi=31000, unix=START + 901), START + 900)
    page = P.page_state('id-test')
    assert (page['title'], page['titles'], page['games']) == ('jaws_le', ['godzilla_le', 'jaws_le'], 1)
    assert P.page_state('id-test', 'godzilla_le')['game_s'] == 60
    assert P.page_state('id-test', 'gone')['title'] == 'jaws_le'


# ---- the kept counts --------------------------------------------------------------------------------------------

def test_a_counted_game_is_not_read_again_until_something_changes(store, monkeypatch):
    store(head() + game(1000, hit(MADE, 5000), hi=61000))
    read, count = [], P._count_chain
    monkeypatch.setattr(P, '_count_chain', lambda *a: read.append(1) or count(*a))
    want = P.page_state('id-test')
    assert P.page_state('id-test') == want and len(read) == 1
    store(head(start=START + 900) + game(1000, hit(MADE, 5000), hi=61000), START + 900)
    assert P.page_state('id-test')['games'] == 2 and len(read) == 2                # only the new one
    monkeypatch.setattr(P, 'VERSION', P.VERSION + 1)
    P.page_state('id-test')
    assert len(read) == 4
    monkeypatch.setattr(P, 'switch_names', lambda title: {MADE: 'Other Ramp Exit'})
    assert shot(P.page_state('id-test'), 'Other Ramp')['made'] == 2 and len(read) == 6
    (store.dir / P.CACHE).write_text('{broken', encoding='utf-8')
    assert P.page_state('id-test')['games'] == 2


def test_a_deleted_recording_leaves_the_counts(store):
    a = store(head() + game(1000, b'', hi=61000))
    store(head(start=START + 900) + game(1000, b'', hi=61000), START + 900)
    assert P.page_state('id-test')['games'] == 2
    os.remove(store.dir / a)
    assert P.page_state('id-test')['games'] == 1
    assert len(json.loads((store.dir / P.CACHE).read_text(encoding='utf-8'))['recordings']) == 1


def test_a_long_history_fills_in_newest_first(store):
    for i in range(6):
        store(head(start=START + i * 900) + game(1000, b'', hi=61000, unix=START + i * 900), START + i * 900)
    clock = iter(range(1000))
    real, P.time.monotonic = P.time.monotonic, lambda: next(clock)
    try:
        got = P.page_state('id-test', within=2.5)
    finally:
        P.time.monotonic = real
    assert 0 < got['games'] < 6 and got['games'] + got['left'] == 6
    assert got['trend'][-1]['start'] == START + 5 * 900
    done = P.page_state('id-test', within=60)
    assert (done['games'], done['left']) == (6, 0)


def test_no_history_is_an_empty_page(store):
    page = P.page_state('id-nobody')
    assert (page['games'], page['shots'], page['trend'], page['game_s'], page['left']) == (0, [], [], None, 0)
    assert not os.path.exists(store.dir.parent / 'id-nobody')


def test_removing_the_history_removes_the_counts(store):
    store(head() + game(1000, b'', hi=61000))
    P.page_state('id-test')
    assert (store.dir / P.CACHE).is_file()
    MH.wipe(mid='id-test')
    assert not (store.dir / P.CACHE).exists()


# ---- the page ---------------------------------------------------------------------------------------------------

def text(ms, tag, words):
    b = words.encode()
    return b''.join(rec(ms, F.TEXT, ord(tag), i // 8, *struct.unpack('<II', b[i:i + 8].ljust(8, b'\0')))
                    for i in range(0, len(b), 8))


def who(ms, player, how, words):
    """What the runtime writes when it learns who a player is."""
    return text(ms, 'P', words) + rec(ms, F.MARK, F.MARK_PLAYER, player, how, ms)


LOGIN = '39932beefbf74618a2a144ce4c455c9d'


def two_players(store):
    """Player 1 is signed in, makes 2 and misses 1; player 2 makes 1 and enters initials after the game."""
    up = lambda ms, p: rec(ms, F.MARK, F.MARK_PLAYER_UP, p, 0, ms)              # noqa: E731
    store(head() + game(1000, who(1010, 1, F.PLAYER_LOGIN, LOGIN) + up(1020, 1) + hit(MADE, 5000, 9000)
                        + hit(ENTER, 15000), hi=None, ball_ends=((1, 30000),))
          + up(31000, 2) + hit(MADE, 35000) + mark(60000, F.MARK_BALL_END, 2)
          + rec(61000, F.SCORE, 1, 0, 5000) + rec(61000, F.SCORE, 2, 0, 9000) + mark(61000, F.MARK_GAME_OVER)
          + who(70000, 1, F.PLAYER_INITIALS, 'AAA') + who(71000, 2, F.PLAYER_INITIALS, 'BOB'))


def test_shots_balls_and_scores_go_to_the_player_who_was_up(store):
    two_players(store)
    page = P.page_state('id-test')
    assert [(r['name'], r['games'], r['best'], r['made'], r['missed'], r['won'], r['against'])
            for r in sorted(page['people'], key=lambda r: r['name'])] == [
        ('AAA', 1, 5000, 2, 1, 0, 1), ('BOB', 1, 9000, 1, 0, 1, 1)]
    assert shot(page, 'Left Ramp')['made'] == 3
    one = P.page_state('id-test', player='bob')
    assert (one['player_name'], one['best'], one['balls'], shot(one, 'Left Ramp')['made']) == ('BOB', 9000, 1, 1)
    assert one['trend'][0]['scores'] == [9000] and one['trend'][0]['all'] == [5000, 9000]
    assert P.page_state('id-test', player='nobody')['player'] == ''


def test_initials_a_login_entered_are_that_login_in_other_games(store):
    two_players(store)
    store(head(start=START + 9000) + game(1000, hit(MADE, 5000), hi=61000, unix=START + 9001)
          + who(65000, 1, F.PLAYER_INITIALS, 'aaa'), start=START + 9000)
    people = {r['name']: r['games'] for r in P.page_state('id-test')['people']}
    assert people == {'AAA': 2, 'BOB': 1}


def test_names_the_owner_gives(store):
    two_players(store)
    assert P.rename('id-test', 'aaa', '  Alice   Archer ') == 'alice archer'
    page = P.page_state('id-test')
    assert {r['name'] for r in page['people']} == {'Alice Archer', 'BOB'}
    game_id = page['trend'][0]['id']
    P.seat('id-test', game_id, 2, 'Bobby')
    assert [n for _, n in P.page_state('id-test')['trend'][0]['who']] == ['Alice Archer', 'Bobby']
    P.rename('id-test', 'bobby', 'Rob')                      # a name typed for one game can be changed too
    assert [n for _, n in P.page_state('id-test')['trend'][0]['who']] == ['Alice Archer', 'Rob']
    P.seat('id-test', game_id, 2, '')                        # back to what the machine recorded
    assert [n for _, n in P.page_state('id-test')['trend'][0]['who']] == ['Alice Archer', 'BOB']
    P.rename('id-test', 'bob', 'alice archer')               # one name is one person
    assert [r['games'] for r in P.page_state('id-test')['people']] == [2]
    MH.wipe(mid='id-test')
    assert not (store.dir / MH.PLAYERS).exists()


def test_a_name_typed_on_the_phone_is_who_played(store):
    """PAD-2467: a typed name is a person as it is, with initials of its own in every other game too; initials that went
    with two people's names are nobody's."""
    up = lambda ms, p: rec(ms, F.MARK, F.MARK_PLAYER_UP, p, 0, ms)              # noqa: E731
    store(head() + game(1000, who(1010, 1, F.PLAYER_NAME, 'Ann') + up(1020, 1) + hit(MADE, 5000) + up(20000, 2)
                        + who(20010, 2, F.PLAYER_NAME, 'Zo\u00eb') + hit(MADE, 25000), hi=61000)
          + who(65000, 1, F.PLAYER_INITIALS, 'aqz') + who(66000, 2, F.PLAYER_INITIALS, 'zoe'))
    names = lambda: [[n for _, n in g['who']] for g in P.page_state('id-test')['trend']]
    assert names() == [['Ann', 'Zo\u00eb']]
    store(head() + game(1000, hit(MADE, 5000), hi=61000) + who(65000, 1, F.PLAYER_INITIALS, 'AQZ'), start=START + 9000)
    store(head() + game(1000, who(1010, 1, F.PLAYER_NAME, 'ANN') + hit(MADE, 5000), hi=61000), start=START + 18000)
    assert sorted(n[0].casefold() for n in names()) == ['ann'] * 3
    store(head() + game(1000, who(1010, 1, F.PLAYER_NAME, 'Ann') + hit(MADE, 5000), hi=61000)
          + who(65000, 1, F.PLAYER_INITIALS, 'BOB'), start=START + 27000)
    assert ['AQZ'] in names() and names()[0][0] == 'Ann'


def test_a_login_without_initials_gets_a_number_and_an_old_game_no_name(store):
    store(head() + game(1000, who(1010, 1, F.PLAYER_LOGIN, LOGIN), hi=61000))
    store(head(start=START + 9000) + game(1000, b'', hi=61000, unix=START + 9001), start=START + 9000)
    page = P.page_state('id-test')
    assert [r['name'] for r in page['people']] == ['Insider player 1']
    assert [g['who'] for g in page['trend']] == [[('insider player 1', 'Insider player 1')], [('', '')]]


# ---- the tab ----------------------------------------------------------------------------------------------------

def test_the_tab_opens_picks_names_and_leaves(store, tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    at = '192.168.1.77'
    mid = MH.id_for_address(at)
    os.rename(store.dir, tmp_path / mid)
    (tmp_path / mid / ('%d-001.rec' % START)).write_bytes(head() + game(1000, hit(MADE, 5000), hi=61000))
    monkeypatch.setattr(P, 'picture', lambda title: None)
    with web_app(tmp_path / 'a', mfr='stern') as w:
        net, tab = w.window.service('network'), w.window.service('playstats')

        def until(ok):
            end = time.time() + 10
            while time.time() < end:
                w.drain()
                if tab.get('page') and not tab.get('busy') and ok(tab.get('page')):
                    return tab.get('page')
                time.sleep(.02)
            raise AssertionError(tab.get('page'), tab.get('why'))
        w.run(lambda: net.set(address=''))
        w.drain()
        assert w.call('network.stats_open') is False
        w.run(lambda: net.set(address=at))
        w.drain()
        assert w.call('network.stats_open') is True               # the Network tab's button goes to the tab
        page = until(lambda p: p['games'] == 1)
        assert w.window.ctx.store.get('shell', 'tab') == 'playstats'
        assert tab.get('machine') == mid and page['title'] == 'godzilla_le'
        assert w.call('playstats.name_seat', page['trend'][0]['id'], 1, 'Zed') is True
        until(lambda p: [r['name'] for r in p['people']] == ['Zed'])
        assert w.call('playstats.pick', 'godzilla_le', 'ten', 'zed') is True
        until(lambda p: p['span'] == 'ten' and p['player'] == 'zed')
        assert w.call('playstats.rename', 'zed', 'Zoe') is True
        until(lambda p: p['player_name'] == 'Zoe' and p['span'] == 'ten')
        # left while it still reads: the answer that comes late is dropped
        go, was = [], P.page_state

        def slow(*a, **k):
            while not go:
                time.sleep(.01)
            return was(*a, **k)
        monkeypatch.setattr(P, 'page_state', slow)
        assert w.call('playstats.pick', '', 'all', '') is True
        w.call('ui.select_tab', 'network')
        go.append(1)
        time.sleep(.3)
        w.drain()
        assert tab.get('page')['span'] == 'ten'


def test_shot_names_read_well():
    """An all-capitals name is written normally, hyphens too; lit letters stay; two like names both stay whole."""
    assert [P._said(n) for n in ("GROOT TARGET-LEFT", "DUNGEON OPTO-LOWER", "(B)ATTLE TARGET", "LEFT RAMP OPTO")] == [
        "Groot Target-Left", "Dungeon Lower", "(B)ATTLE Target", "Left Ramp"]
    got = {s["name"] for s in P.shot_map(P.switch_names("fallout_le"))}
    assert {"Outer Loop", "Outer Loop Exit"} <= got
    assert not any("10 PT" in n or " bit " in n for n in got)


def test_offered_on_spike_2_and_3():
    class M:
        key, current_era = "stern", "spike3"
    assert P.offered(M)
    M.current_era = "sam"
    assert not P.offered(M)


def test_titles_read_well():
    assert [P.title_name(t) for t in ('godzilla_le', 'jurassic_park_pro', 'stranger_things', 'elvira3', 'pokemon_le')] \
        == ['Godzilla LE', 'Jurassic Park Pro', 'Stranger Things', "Elvira's House of Horrors", 'Pokemon LE']


@pytest.mark.parametrize('entrances, made, dead', [(20, 0, True), (19, 0, False), (40, 1, False)])
def test_a_shot_reached_often_and_never_made_is_pointed_out(store, monkeypatch, entrances, made, dead):
    names = {(8, 1): 'LEFT RAMP ENTER', (8, 2): 'LEFT RAMP EXIT'}
    monkeypatch.setattr(P, 'switch_names', lambda title: names)
    monkeypatch.setattr(P, 'recordings', lambda mid, within=None: ([{'title': 'x_le', 'files': [], 'games': [
        {'start': START, 'seconds': 60, 'finished': True, 'scores': [1], 'balls': [],
         'players': 1, 'who': {}, 'by': {}, 'shots': {'8/2': [made, entrances - made]}, 'hits': {}}]}], 0))
    monkeypatch.setattr(P, '_file_of', lambda chain, start: '')
    assert [(s['name'], s['dead']) for s in P.page_state('id-test')['shots']] == [('Left Ramp', dead)]
