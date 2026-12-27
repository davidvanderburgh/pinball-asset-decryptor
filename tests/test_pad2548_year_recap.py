"""PAD-2548: your year in pinball - the numbers of a year over every machine, the page's service and the video."""
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from pinball_decryptor.core import machine_history as MH
from pinball_decryptor.core import play_stats as P
from pinball_decryptor.core import trace_record, video_paint
from pinball_decryptor.core import year_recap as Y
from pinball_decryptor.core import year_video as V
from tests.test_pad2490_trace_history import a_game
from tests.test_play_stats import ENTER, MADE, NAMES, SCOOP, game, head, hit, store  # noqa: F401 (store is a fixture)
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parents[1]


def at(y, mo, d, h=20, mi=0):
    return int(time.mktime((y, mo, d, h, mi, 0, 0, 0, -1)))


def one(start, scores=(1000,), body=b'', title='godzilla_le', over=True, ends=None):
    """A recording of one game that started at *start*, 90 s long."""
    ends = ends or tuple((p, 60000 + 1000 * p) for p in range(1, len(scores) + 1))
    return head(start=start - 1, title=title) + game(1000, body or hit(SCOOP, 5000), hi=91000 if over else None,
                                                     scores=scores, ball_ends=ends, unix=start)


def year(*mids, y=0, player='', now=None):
    data, left = Y.collect([(m, 'Machine ' + m) for m in mids or ('id-test',)])
    assert left == 0
    return Y.recap(data, y, player, now)


# ---- which games -------------------------------------------------------------------------------------------------------

def test_a_year_starts_and_ends_at_midnight_here(store):
    for start in (at(2025, 12, 31, 23, 58), at(2026, 1, 1, 0, 1), at(2026, 12, 31, 23, 58), at(2027, 1, 1, 0, 1)):
        store(one(start), start)
    r = year(y=2026)
    assert (r['games'], r['years'], r['months'][0], r['months'][11]) == (2, [2027, 2026, 2025], 1, 1)
    assert Y.seen_years(['id-test', 'id-not-there']) == [2027, 2026, 2025]


def test_january_opens_with_the_year_that_ended():
    assert Y.first_year([2027, 2026], at(2027, 1, 5)) == 2026
    assert Y.first_year([2027, 2026], at(2027, 2, 5)) == 2027
    assert Y.first_year([2027], at(2027, 1, 5)) == 2027
    assert Y.first_year([2024], at(2027, 1, 5)) == 2024
    assert Y.first_year([]) == 0


def test_a_night_goes_on_past_midnight(store):
    for start in (at(2026, 5, 1, 23, 50), at(2026, 5, 2, 0, 30), at(2026, 5, 2, 4, 30), at(2026, 5, 2, 20), at(2026, 5, 2, 21)):
        store(one(start, (start % 1000,)), start)
    r = year(y=2026)
    assert (r['night']['date'], r['night']['games'], r['days']) == ('2026-05-01', 3, 2)


def test_games_from_before_the_clock_was_set_are_in_no_year(store):
    (store.dir / '0000005000-001.rec').write_bytes(one(5000))
    store(one(at(2026, 3, 3)), at(2026, 3, 3))
    r = year(y=2026)
    assert (r['games'], r['undated'], r['years']) == (1, 1, [2026])


def test_no_games_is_an_empty_year(store):
    r = year()
    assert (r['games'], r['year'], r['machine'], r['night'], r['scores'], r['busiest']) == (0, 0, None, None, [], None)
    assert V.scenes(r) == [] and Y.seen_years(['id-test']) == []


# ---- the numbers -------------------------------------------------------------------------------------------------------

def test_a_game_without_an_end_is_never_a_best_score(store):
    store(one(at(2026, 3, 3), (9000000,), over=False), at(2026, 3, 3))
    store(one(at(2026, 3, 4), (5000,)), at(2026, 3, 4))
    r = year(y=2026)
    assert r['games'] == 2 and [s['score'] for s in r['scores']] == [5000]


def test_each_player_has_a_year_of_their_own(store):
    a, b = at(2026, 3, 3), at(2026, 7, 4)
    first, second = store(one(a, (5000, 9000)), a), store(one(b, (7000,)), b)
    games = [g for m in Y.collect([('id-test', 'x')])[0] for g in m['games']]
    ids = {g['start']: g['id'] for g in games}
    P.seat('id-test', ids[a], 1, 'Ann')
    P.seat('id-test', ids[a], 2, 'Ben')
    P.seat('id-test', ids[b], 1, 'Ann')
    everyone = year(y=2026)
    who = {name: i for i, name in everyone['people']}
    assert set(who) == {'Ann', 'Ben'} and everyone['scores'][0]['score'] == 9000
    ann, ben = year(y=2026, player=who['Ann']), year(y=2026, player=who['Ben'])
    assert (ann['games'], ann['balls'], ann['scores'][0]['score'], ann['player_name']) == (2, 2, 7000, 'Ann')
    assert (ben['games'], ben['balls'], ben['scores'][0]['score']) == (1, 1, 9000)
    assert year(y=2026, player='nobody')['player'] == ''                    # a player of another year: everyone
    assert first != second


def test_two_machines_of_one_title_are_told_apart(store, tmp_path):
    for mid, days in (('id-test', (3,)), ('id-two', (4, 5))):
        (tmp_path / mid).mkdir(exist_ok=True)
        for d in days:
            (tmp_path / mid / ('%d-001.rec' % at(2026, 3, d))).write_bytes(one(at(2026, 3, d)))
    m = year('id-test', 'id-two', y=2026)['machine']
    assert (m['label'], m['games'], m['share'], m['machines']) == ('Machine id-two', 2, 67, 2)
    assert year('id-two', y=2026)['machine']['label'] == ''


def test_favorite_shots_are_the_ones_made_most(store):
    store(one(at(2026, 3, 3), body=hit(ENTER, 5000, 20000) + hit(MADE, 6000) + hit(SCOOP, 30000, 40000, 50000)), at(2026, 3, 3))
    shots = year(y=2026)['shots']
    assert [(s['name'], s['made'], s['of']) for s in shots] == [('Center Scoop', 3, None), ('Left Ramp', 1, 2)]


def test_another_makers_games_are_in_the_year(store, tmp_path):
    (tmp_path / 'id-jjp').mkdir()
    start = at(2026, 6, 6)
    (tmp_path / 'id-jjp' / ('%d-001.rec' % start)).write_bytes(
        trace_record.split(a_game('jjp', 1, start).encode(), live=False)[0][0][1])
    store(one(at(2026, 3, 3)), at(2026, 3, 3))
    r = year('id-test', 'id-jjp', y=2026)
    assert (r['games'], r['titles'], len(r['scores'])) == (2, 2, 2)


# ---- games whose recordings are gone -----------------------------------------------------------------------------------

def test_a_full_history_drops_the_files_and_keeps_their_games(store):
    starts = [at(2026, m, 3) for m in (1, 2, 3)]
    names = [store(one(s, (s % 5000,)), s) for s in starts]
    before = year(y=2026)
    pad = store.dir / ('%d-001.crash' % at(2026, 4, 3))
    pad.write_bytes(b'\0' * ((1 << 20) - os.path.getsize(store.dir / names[2])))
    assert MH.prune('id-test', 1) == 2
    assert not (store.dir / names[0]).exists() and (store.dir / names[2]).exists()
    assert MH.state('id-test')['dropped'] == [n[:-4] for n in names[:2]]
    after = year(y=2026)
    for k in ('games', 'months', 'scores', 'shots', 'seconds', 'balls'):
        assert after[k] == before[k], k
    assert P.page_state('id-test')['games'] == 1                             # the page has only games it can open
    store(one(starts[0], (starts[0] % 5000,)), starts[0])                    # fetched once more: not there twice
    assert year(y=2026)['games'] == 3
    pad.unlink()
    for n in os.listdir(store.dir):
        if n.endswith('.rec'):
            os.remove(store.dir / n)
    assert Y.seen_years(['id-test']) == [2026]                               # offered with every file gone


def test_deleting_a_history_deletes_the_kept_games(store):
    store(one(at(2026, 1, 3)), at(2026, 1, 3))
    MH.prune('id-test', 0)
    assert (store.dir / MH.PAST).exists() and year(y=2026)['games'] == 1
    MH.wipe(mid='id-test')
    assert not (store.dir / MH.PAST).exists() and year(y=2026)['games'] == 0


# ---- the video ---------------------------------------------------------------------------------------------------------

def test_the_video_has_the_letters_of_the_apps_display():
    js = (ROOT / 'pinball_decryptor/webui/static/js/core/dots.js').read_text(encoding='utf-8')
    body = js[js.index('GLYPHS'):]
    found = dict((a or b, g) for a, b, g in re.findall(r'''(?:"([^"]+)"|\b([A-Z0-9]))\s*:\s*"([0-9a-f]{14})"''', body))
    assert found == V.GLYPHS


def test_long_names_and_names_in_other_letters_fit():
    for name in ('Teenage Mutant Ninja Turtles LE', 'The Lord of the Rings Extraordinarily Long Edition', 'X' * 80):
        assert all(a.shape[1] <= V.W - 8 for a in V.title_lines(name)), name
    assert (V.word('José') == V.word('JOSE')).all()
    assert V.word('Юля').any()


def sample(store):
    for d in range(1, 4):
        store(one(at(2026, d, 3), (d * 1000, 500)), at(2026, d, 3))
    return year(y=2026)


def test_every_scene_draws_at_any_time(store):
    r = sample(store)
    show, d = V.scenes(r), V.Display()
    assert len(show) == 8
    for i, (seconds, _, _) in enumerate(show):
        for t in (0, .3, seconds / 2, seconds):
            V.frame_at(d, show, i, t)
        assert d.dots.any() and d.picture().shape == (720, 1280, 3)


@pytest.fixture
def short(monkeypatch):
    """The video's first second only: every frame of it is tested above."""
    real = V.scenes
    monkeypatch.setattr(V, 'scenes', lambda r: [(1.0,) + s[1:] for s in real(r)[:1]])


def _ffmpeg():
    from pinball_decryptor.core.audio import find_ffmpeg
    return find_ffmpeg()


@pytest.mark.skipif(not _ffmpeg(), reason='needs ffmpeg')
def test_the_video_is_written_with_sound_and_cancel_leaves_the_old_one(store, tmp_path, short):
    r, out, told = sample(store), tmp_path / 'year.mp4', []
    V.render(r, str(out), progress=lambda f, text: told.append(f))
    said = subprocess.run([_ffmpeg(), '-hide_banner', '-i', str(out)], capture_output=True, text=True).stderr
    assert 'h264' in said and '1280x720' in said and 'Audio: aac' in said and told
    was = out.read_bytes()
    with pytest.raises(V.Cancelled):
        V.render(r, str(out), cancel=lambda: True)
    assert out.read_bytes() == was
    assert not [n for n in os.listdir(tmp_path) if n.startswith('year') and n != 'year.mp4']


# ---- the page's service ------------------------------------------------------------------------------------------------

def wait(app, what, most=20):
    end = time.time() + most
    while not what():
        assert time.time() < end, 'never came'
        app.pump() if hasattr(app, 'pump') else time.sleep(.01)


@pytest.fixture
def tab(store, tmp_path_factory, monkeypatch):
    from pinball_decryptor.webui.tabs import play_stats as page
    monkeypatch.setattr(page.machine_backups, 'known', lambda: [])
    with web_app(tmp_path_factory.mktemp('app'), mfr='stern') as w:
        yield w, w.window.service('playstats')


def test_the_page_opens_changes_year_and_closes(tab, store):
    w, s = tab
    for y in (2025, 2026):
        store(one(at(y, 3, 3)), at(y, 3, 3))
    s._machines()
    assert s.get('year') in (2025, 2026) and s.get('recap') is None
    s.recap_open()
    wait(w, lambda: s.get('recap') and not s.get('recap_busy'))
    assert s.get('recap')['games'] == 1 and s.get('recap')['left'] == 0
    s.recap_open(2025)
    wait(w, lambda: s.get('recap')['year'] == 2025)
    s.recap_close()
    assert s.get('recap') is None and not s.get('recap_busy')


def test_leaving_the_tab_drops_the_recap(tab, store):
    w, s = tab
    store(one(at(2026, 3, 3)), at(2026, 3, 3))
    s.recap_open()
    s.on_hide()
    time.sleep(.5)
    wait(w, lambda: True)
    assert s.get('recap') is None and not s.get('recap_busy')


def test_the_video_is_saved_from_the_page(tab, store, tmp_path, monkeypatch):
    from pinball_decryptor.webui.tabs import play_stats as page
    w, s = tab
    out, asked, made, said = tmp_path / 'v.mp4', [], [], []
    monkeypatch.setattr(page.compat.filedialog, 'asksaveasfilename', lambda **kw: asked.append(kw) or str(out))
    monkeypatch.setattr(page.compat.messagebox, 'askyesno', lambda *a, **kw: said.append(a) and False)
    monkeypatch.setattr(page.compat.messagebox, 'showerror', lambda *a, **kw: said.append(a))
    monkeypatch.setattr(V, 'render', lambda r, path, cancel, progress: made.append((r['year'], path)))
    assert s.recap_save() is False and not asked                              # nothing is open
    store(one(at(2026, 3, 3)), at(2026, 3, 3))
    s._machines()
    s.recap_open(2026)
    wait(w, lambda: s.get('recap') and not s.get('recap_busy'))
    s.set(recap_busy=True)
    assert s.recap_save() is False                                            # still counting
    s.set(recap_busy=False)
    assert s.recap_save() is True
    wait(w, lambda: said)
    assert made == [(2026, str(out))] and asked[0]['initialfile'] == 'My year in pinball 2026.mp4'
    assert 'is saved' in said[0][1]

    def broken(*a, **kw):
        raise video_paint.PaintError('no ffmpeg here')
    monkeypatch.setattr(V, 'render', broken)
    said.clear()
    wait(w, lambda: not w.window.service('shellx').get('job'))
    assert s.recap_save() is True
    wait(w, lambda: said)
    assert 'no ffmpeg here' in said[0][1]
