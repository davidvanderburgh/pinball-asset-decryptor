"""PAD-1792: a recorded machine game as a timeline - from this computer's copy of the history or a logs zip."""
import json
import os
import struct
import zipfile

from pinball_decryptor.core import flight_record as F
from pinball_decryptor.core import game_timeline as T
from pinball_decryptor.core import machine_history as MH
from pinball_decryptor.core import machine_replay as MRP

START = 1796176100          # the game's start, the machine's unix time
SHIFT = 5000                # mode.log's clock minus the recorder's


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return struct.pack('<IBBHII', ms, kind, node, rid, a, b)


def text(tag, part, s):
    a, b = struct.unpack('<II', s.encode().ljust(8, b'\0'))
    return rec(0, F.TEXT, ord(tag), part, a, b)


def named(s):
    """The runtime names a mode in 8-byte parts before its mark."""
    return b''.join(text('M', i, s[i * 8:i * 8 + 8]) for i in range((len(s) + 7) // 8))


def mark(ms, what, rid=0, a=0):
    return rec(ms, F.MARK, what, rid, a, ms + SHIFT)


def maser_game():
    """The PAD-1785 game, shaped as the machine records it: Start, the game, the Maser target starting the Titan
    Clash video mode while the ball rolls, the outlane, the ball ending, the game over."""
    blob = rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, START - 1)
    blob += text('E', 0, '/games/g') + text('E', 1, 'odzilla_') + text('E', 2, 'le/game')
    blob += text('G', 0, 'godzilla') + text('G', 1, '_le 1.16')
    blob += rec(10, F.SWSTATE, 1, 0, 0, 0)
    blob += rec(500, F.SWITCH, 1, 3, 1) + rec(600, F.SWITCH, 1, 3, 0)            # Start
    hi = 4 << 8                                                                  # closed when high
    blob += (rec(1000, F.SWMAP, 1, 3, 3 | hi) + rec(1000, F.SWMAP, 1, 48, 5 | hi) + rec(1000, F.SWMAP, 1, 12, 6 | hi)
             + rec(1000, F.SWMAP, 1, 60, 7 | hi))
    blob += mark(1000, F.MARK_GAME_START, 1, START)
    blob += mark(1100, F.MARK_BALL_START, 1, 1)
    blob += rec(1200, F.COIL, 2, 4, 1 | 255 << 8 | 30 << 16)                     # the plunger
    blob += rec(5000, F.SWITCH, 1, 5, 1) + rec(5040, F.SWITCH, 1, 5, 0)         # the Maser target
    blob += named('Titan Clash') + mark(5100, 8, 1, 50)
    for i in range(6):                                                           # a light show: one event
        blob += rec(5200 + i * 20, F.OUT, 3, 0x40)
    blob += named('Titan Clash') + mark(9000, 8, 1, 50)                          # started again
    blob += named('Frenzy') + mark(9100, 10)
    blob += rec(12000, F.SWITCH, 1, 6, 1) + rec(12300, F.SWITCH, 1, 6, 0)       # the outlane
    blob += rec(13000, F.SCORE, 1, 0, 123456)
    blob += mark(13100, F.MARK_BALL_END, 1, 1)
    blob += named('Titan Clash') + mark(13200, 9)
    blob += rec(14000, F.FAULT, 3, 0x40, 1, 8 << 16)                                    # no answer
    blob += mark(15000, F.MARK_GAME_OVER, 1)
    return blob


MODE_LOG = ("%8d [pad] port godzilla_le 1.16, other boot\n" % 1
            + "%8d [Titan Clash] old boot line\n" % 9000
            + "%8d [pad] port godzilla_le 1.16, this boot\n" % 10
            + "%8d [Titan Clash] video mode begins, ball in play\n" % (5100 + SHIFT)
            + "%8d [Titan Clash] the ball drained\n" % (12300 + SHIFT)
            + "%8d [pad] long after\n" % (90000 + SHIFT))

HEALTH = ("s %d up=50 load=120 cpu=455 game=301 free=1 avail=204800 rss=9 rss0=9 temp=61000 frame=900/41000/100 "
          "late=2\nm %d calls=10 us=500 max=90 over=0 refused=0 logs=3 heap=4 name=Titan Clash\n"
          "s %d up=60 cpu=200\n" % (START + 10, START + 10, START + 9999))

CRASH = ("number: 3\ntime: %d\nwhen: now\nsummary: a segfault in the game\nsignal: 11\nmode: Titan Clash\n\n"
         "r0 0\n" % (START + 14))


def logs_zip(path, history=True):
    with zipfile.ZipFile(path, 'w') as z:
        if history:
            z.writestr('dump/pad_history/%d-001.rec' % (START - 1), maser_game())
        z.writestr('dump/mode.log', MODE_LOG)
        z.writestr('dump/pad_health', HEALTH)
        z.writestr('dump/pad_crashes/crash-03.txt', CRASH)
    return str(path)


def lane(tl, name):
    return [(t, n, w) for t, ln, n, w, *_ in tl['events'] if ln == name]


def test_a_logs_zip_from_another_pc_puts_every_lane_on_the_games_clock(tmp_path):
    b = T.from_zip(logs_zip(tmp_path / 'logs.zip'))
    (g,) = T.games(b)
    assert g['started'] == START and g['seconds'] == 14 and g['title'] == 'godzilla_le 1.16'
    tl = T.build(b, g['key'], {'switch': {(1, 5): 'Maser Target'}, 'coil': {(2, 4): 'Plunger'}})
    assert tl['lo'] == -5000 and tl['end_ms'] == 14000
    sw = lane(tl, 'switch')
    assert sw[:2] == [(-500, 'switch 3 (board 1 bit 3)', 'closed'), (-400, 'switch 3 (board 1 bit 3)', 'opened')]
    assert (4000, 'Maser Target', 'closed') in sw and (4040, 'Maser Target', 'opened') in sw
    assert lane(tl, 'coil') == [(200, 'Plunger', 'fired (power 255/30)')]
    assert lane(tl, 'lamp') == [(4200, 'board 3', '6 frames sent')]               # a light show: one event
    assert lane(tl, 'board') == [(13000, 'board 3', 'no answer (got 0 of 8 bytes)')]
    modes = lane(tl, 'mode')
    # the marks and the mode log's lines, joined on one clock; the other boot's line is left out
    assert (4100, 'Titan Clash', 'started as a layer (priority 50)') in modes
    assert (4100, 'Titan Clash', 'video mode begins, ball in play') in modes
    assert (11300, 'Titan Clash', 'the ball drained') in modes
    assert (8100, 'Frenzy', 'start refused: another mode was running') in modes
    assert (12200, 'Titan Clash', 'stopped') in modes
    assert not any('old boot' in w or 'long after' in w for _t, _n, w in modes)
    marks = lane(tl, 'mark')
    assert (12100, 'Ball 1', 'ball 1 ended (player 1), scores 123,456') in marks
    assert (14000, 'Game', 'game over') in marks
    (h,) = lane(tl, 'health')
    assert h[0] == 10000 and 'processor 46%, the game 30%' in h[2] and '61 °C' in h[2] and '200 MB' in h[2]
    assert 'slowest frame 41 ms' in h[2] and '2 late ticks' in h[2]
    (c,) = lane(tl, 'crash')
    assert c[0] == 14000 and c[2] == 'a segfault in the game (mode Titan Clash running)'
    i = [r[1] for r in tl['events']].index('crash')
    assert tl['details'][i].startswith('number: 3') and 'mode Titan Clash: calls=10' in tl['details'][
        [r[1] for r in tl['events']].index('health')]
    assert [ln for _t, ln, *_ in tl['events']] and tl['events'] == sorted(tl['events'], key=lambda r: r[0])
    s = tl['summary']
    assert s['scores'] == [123456] and s['players'] == 1 and s['balls'] == 1 and s['seconds'] == 14
    assert s['modes'] == [{'name': 'Titan Clash', 'starts': 2, 'layer': True}] and s['refused'] == ['Frenzy']
    # switches 3 (Start, before the game) and 7 (never touched) were not hit in it
    assert s['switches'] == 4 and s['never_hit'] == ['switch 3 (board 1 bit 3)', 'switch 60 (board 1 bit 7)']
    assert s['faults'] == 1 and len(s['crashes']) == 1


def test_the_visible_span_copies_as_text(tmp_path):
    b = T.from_zip(logs_zip(tmp_path / 'logs.zip'))
    tl = T.build(b, T.games(b)[0]['key'])
    out = T.export_text(tl, 4000, 12000, None, '')
    assert 'game started' in out and 'Shown: 0:04.000 to 0:12.000' in out
    assert '0:04.100  Our modes    Titan Clash: started as a layer (priority 50)' in out
    assert '0:11.300  Our modes    Titan Clash: the ball drained' in out
    assert 'game over' not in out and 'plunger' not in out.lower()
    only = T.export_text(tl, tl['lo'], tl['hi'], ['mode'], 'drained')
    assert only.count('\n') == 4 and 'matching "drained"' in only
    assert 'nothing happened' in T.export_text(tl, 100000, 100001)


def test_a_zip_without_history_or_trace_is_said_plainly(tmp_path):
    p = tmp_path / 'x.zip'
    with zipfile.ZipFile(p, 'w') as z:
        z.writestr('dump/mode.log', MODE_LOG)
    try:
        T.from_zip(str(p))
    except T.TimelineError as e:
        assert 'no recorded game' in str(e)
    else:
        raise AssertionError('read')
    (tmp_path / 'bad.zip').write_bytes(b'not a zip')
    try:
        T.from_zip(str(tmp_path / 'bad.zip'))
    except T.TimelineError as e:
        assert 'not a logs zip' in str(e)


def test_a_trace_only_game_shows_its_switches_and_ball_ends(tmp_path):
    p = tmp_path / 'old.zip'
    trace = ("[trace] 1000 ms game 1 start at 1796176000 - godzilla_le 1.16, switches 1..98\n"
             "[swstate] 1000 ms closed 33,66\n[sw] 2000 ms +40h\n[sw] 2100 ms -40h\n"
             "[trace] 5000 ms ball_end 1 player 1 scores 1000 0 0 0\n[trace] 9000 ms game 1 over scores 2000 0 0 0\n")
    with zipfile.ZipFile(p, 'w') as z:
        z.writestr('dump/pad_input_trace', trace)
        z.writestr('dump/mode.log', "     100 [pad] port godzilla_le 1.16\n    1500 [Frenzy] begins\n")
    b = T.from_zip(str(p))
    (g,) = T.games(b)
    assert g['source'] == 'trace' and 'switches only' in g['label']
    tl = T.build(b, g['key'])
    assert (1000, 'switch 40', 'closed') in lane(tl, 'switch')
    assert (4000, 'Ball 1', 'ball 1 ended (player 1), scores 1,000') in lane(tl, 'mark')
    assert (500, 'Frenzy', 'begins') in lane(tl, 'mode')
    assert tl['notes'] and tl['summary']['modes'][0]['name'] == 'Frenzy'


def test_a_game_from_this_computers_copy_and_the_modes_it_ran(tmp_path, monkeypatch):
    monkeypatch.setattr(MH, 'root', lambda: str(tmp_path))
    mid = 'id-test'
    d = tmp_path / mid
    d.mkdir()
    name = '%d-001.rec' % (START - 1)
    (d / name).write_bytes(maser_game())
    b = T.from_history(mid, name, str(d))
    (g,) = T.games(b)
    tl = T.build(b, g['key'])
    assert tl['origin'].startswith("this computer's copy")
    assert any('Grab logs' not in n and 'logs zip' in n for n in tl['notes'])
    assert not lane(tl, 'health')                                    # only the flight record is on the PC
    # the index line says the modes, so a mode's page finds the game
    assert F.summary(maser_game(), name)['modes'] == ['Titan Clash']
    found = T.games_with_mode('titan clash')
    assert [(x['mid'], x['file']) for x in found] == [(mid, name)] and 'scores 123,456' in found[0]['label']
    assert T.games_with_mode('Frenzy') == [] and T.games_with_mode('') == []
    # the zip handed to the replay holds the history file
    with zipfile.ZipFile(__import__('io').BytesIO(T.history_zip(b))) as z:
        assert z.namelist() == ['dump/pad_history/' + name]


def test_an_index_from_before_is_read_again_for_the_modes(tmp_path, monkeypatch):
    monkeypatch.setattr(MH, 'root', lambda: str(tmp_path))
    d = tmp_path / 'id-old'
    d.mkdir()
    name = '%d-001.rec' % (START - 1)
    blob = maser_game()
    (d / name).write_bytes(blob)
    (d / 'index.json').write_text(json.dumps({name: {'name': name, 'size': len(blob), 'what': 'game',
                                                     'start': START}}))
    (row,) = MH.kept('id-old')
    assert row['modes'] == ['Titan Clash'] and row['v'] == F.SUMMARY_VERSION


def test_the_replay_reads_the_game_history_in_a_logs_zip(tmp_path):
    logs = MRP.read_logs(logs_zip(tmp_path / 'logs.zip'))
    assert [g.source for g in logs.games] == ['flight'] and logs.games[0].started == START


def test_a_continued_file_carries_the_game_on(tmp_path):
    d = tmp_path / 'm'
    d.mkdir()
    first = rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, START) + mark(1000, F.MARK_GAME_START, 1, START)
    second = (rec(0, F.SESSION_CONT, F.FORMAT, 0, F.MAGIC, START) + mark(70000, F.MARK_BALL_END, 1, 1)
              + mark(71000, F.MARK_GAME_OVER, 1))
    (d / ('%d-001.part' % START)).write_bytes(first)
    (d / ('%d-002.rec' % START)).write_bytes(second)
    (d / ('%d-003.rec' % (START + 500))).write_bytes(rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, START + 500))
    b = T.from_history('m', '%d-001.part' % START, str(d))
    assert sorted(b.history) == ['%d-001.part' % START, '%d-002.rec' % START]
    (g,) = T.games(b)
    tl = T.build(b, g['key'])
    assert tl['end_ms'] == 70000 and tl['summary']['finished'] and os.path.basename(tl['origin']) != ''
    # the history lists the game on the file it ended in: opened there, it still starts in the file before
    b = T.from_history('m', '%d-002.rec' % START, str(d))
    assert sorted(b.history) == ['%d-001.part' % START, '%d-002.rec' % START]


def test_names_found_once_are_kept_for_a_game_opened_later(tmp_path, monkeypatch):
    from pinball_decryptor.core import machine_health as MHE
    from pinball_decryptor.core import wsl_disk
    monkeypatch.setattr(MH, 'root', lambda: str(tmp_path / 'machine_history'))
    found = {'switch': {(8, 3): 'Trough 1'}, 'coil': {(8, 1): 'Trough'}}
    monkeypatch.setattr(MHE, 'names_for_title', lambda title: found)
    assert T.names_for('godzilla_le') == found
    monkeypatch.setattr(MHE, 'names_for_title', lambda title: {'switch': {}, 'coil': {}})
    monkeypatch.setattr(wsl_disk, '_lxss_names', lambda: set())
    assert T.names_for('godzilla_le') == found
    assert T.names_for('other') == {'switch': {}, 'coil': {}}


# ---- PAD-1838: the Video modes tab's page lists the recorded games a video mode was played in ----------------------

LONG_VM = 'Kaiju Harbour Rescue: "Night" Run, Café Edition'      # past 40 characters, a quote and an accent


def video_game(title):
    """A recorded game where a video mode titled *title* started: the machine marks it by the build's VM_TITLE."""
    from pinball_decryptor.plugins.stern.video_mode_build import _c_text
    blob = rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, START - 1)
    blob += text('G', 0, 'godzilla') + text('G', 1, '_le 1.16')
    blob += mark(1000, F.MARK_GAME_START, 1, START)
    blob += named(_c_text(title).upper()) + mark(5100, 8, 1, 50)
    blob += mark(15000, F.MARK_GAME_OVER, 1)
    return blob


def test_a_video_mode_is_found_by_its_title_as_the_machine_records_it(tmp_path, monkeypatch):
    monkeypatch.setattr(MH, 'root', lambda: str(tmp_path))
    d = tmp_path / 'id-vm'
    d.mkdir()
    name = '%d-001.rec' % (START - 1)
    (d / name).write_bytes(video_game(LONG_VM))
    recorded = F.summary(video_game(LONG_VM), name)['modes']
    assert recorded == ["KAIJU HARBOUR RESCUE: 'NIGHT' RUN, CAF? "]
    (g,) = T.games_with_mode(LONG_VM, video=True)
    assert (g['mid'], g['file'], g['mode']) == ('id-vm', name, recorded[0])
    assert T.games_with_mode(LONG_VM) == []                          # a mode maker mode of that name is not it
    assert T.games_with_mode('Kaiju Harbour', video=True) == []


def test_the_video_modes_page_lists_and_opens_them(tmp_path, monkeypatch):
    from pinball_decryptor.core.video_mode import document as D
    from tests.webui_harness import web_app
    store = tmp_path / 'history'
    (store / 'id-vm').mkdir(parents=True)
    name = '%d-001.rec' % (START - 1)
    (store / 'id-vm' / name).write_bytes(video_game(LONG_VM))
    monkeypatch.setattr(MH, 'root', lambda: str(store))
    project = tmp_path / 'proj'
    for slug, title in (('kaiju', LONG_VM), ('other', 'Other one')):
        md = project / 'modes' / slug
        md.mkdir(parents=True)
        D.save(str(md / D.FILE_NAME), D.new(slug, title))
    opened = []
    with web_app(tmp_path / 'a', mfr='stern') as w:
        w.run(lambda: w.window.write_assets_var.set(str(project)))
        w.drain()
        assert w.call('vmodes.refresh') is True
        (g,) = w.call('vmodes.recorded_games', 'kaiju')
        assert g['file'] == name and g['mode'].startswith('KAIJU HARBOUR')
        assert w.call('vmodes.recorded_games', 'other') == []          # not the page's own mode: read from its file
        net = w.window.service('network')
        monkeypatch.setattr(net, 'timeline_open', lambda mid, file, focus=None: opened.append((mid, file, focus)) or True)
        assert w.call('vmodes.open_recorded_game', g['mid'], g['file'], g['mode']) is True
        assert opened == [('id-vm', name, g['mode'])]


def test_both_mode_pages_share_the_recorded_games_list():
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'pinball_decryptor', 'webui', 'static', 'js', 'tabs')
    vm = open(os.path.join(js, 'vmodes.js'), encoding='utf-8').read()
    modes = open(os.path.join(js, 'modes.js'), encoding='utf-8').read()
    assert '<${RecordedGamesList} ns="vmodes" arg=${s.slug} />' in vm
    assert '<${RecordedGamesList} ns="modes" arg=${name} />' in modes
    # a JJP or Spooky folder records none, nor a machine other than Stern Spike 2 / Spike 3 (PAD-2119)
    assert 's.place || s.recorded === false ? null : html`<${Card} title="Recorded games"' in vm
