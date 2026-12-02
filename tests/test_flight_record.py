"""PAD-1787: the machine flight recorder - the PC reader, the shipped preload, the start-up blocks."""
import hashlib
import struct

import pytest

from pinball_decryptor.core import flight_record as F
from pinball_decryptor.core import remote_buttons as B


def rec(ms, kind, node=0, rid=0, a=0, b=0):
    return struct.pack('<IBBHII', ms, kind, node, rid, a, b)


def session(start=1700000000, cont=False):
    return rec(0, F.SESSION_CONT if cont else F.SESSION, F.FORMAT, 0, F.MAGIC, start)


def text(tag, part, s):
    raw = s.encode().ljust(8, b'\0')
    a, b = struct.unpack('<II', raw)
    return rec(0, F.TEXT, ord(tag), part, a, b)


def data_rec(chunk):
    chunk = chunk.ljust(15, b'\0')
    return chunk[:4] + bytes([F.DATA]) + chunk[4:15]


def test_parse_switches_coils_faults_and_text():
    blob = (session() + text('E', 0, '/games/g') + text('E', 1, 'odzilla_') + text('E', 2, 'le/game')
            + rec(10, F.SWITCH, 8, 25, 1) + rec(20, F.SWITCH, 8, 25, 0) + rec(30, F.COIL, 8, 1, 1)
            + rec(31, F.COIL, 8, 1, 3) + rec(40, F.FAULT, 9, 0x11, 1, 12 << 16)
            + rec(50, F.STATS, 0, F.STAT_WRITTEN, 4096, 2))
    (s,) = F.parse(blob)
    assert s.program == '/games/godzilla_le/game' and s.title == 'godzilla_le'
    assert F.switch_counts(s) == {(8, 25): 2}
    assert F.coil_counts(s) == {(8, 1): 1} and F.coil_counts(s, what=(3,)) == {(8, 1): 1}
    assert [e.node for e in F.faults(s)] == [9]
    assert F.cost(s)['written_bytes'] == 4096 and F.cost(s)['writes'] == 2


def test_frame_bytes_ride_on_data_records():
    frame = bytes(range(1, 21))
    blob = session() + rec(5, F.OUT, 9, 0x97 | len(frame) << 8) + data_rec(frame[:15]) + data_rec(frame[15:])
    (s,) = F.parse(blob)
    (e,) = s.events
    assert e.data == frame
    assert 'sent to board 9 command 0x97' in F.describe(e)


def test_a_torn_last_record_is_left_out_and_others_refused():
    blob = session() + rec(1, F.SWITCH, 8, 2, 1)
    assert len(F.parse(blob + b'\1\2\3')[0].events) == 1
    with pytest.raises(F.FormatError):
        F.parse(rec(1, F.SWITCH))
    with pytest.raises(F.FormatError):
        F.parse(rec(0, F.SESSION, F.FORMAT + 1, 0, F.MAGIC, 1))


def test_a_session_carried_into_the_next_file_is_joined():
    old = session(5) + rec(1, F.SWITCH, 8, 2, 1)
    new = session(5, cont=True) + rec(2, F.SWITCH, 8, 2, 0) + session(9) + rec(0, F.COIL, 8, 0, 2)
    out = F.read_files([old, new])
    assert len(out) == 2
    assert F.switch_counts(out[0]) == {(8, 2): 2}
    assert F.coil_counts(out[1]) == {(8, 0): 1}


def test_games_and_scores_from_the_runtime_marks():
    blob = (session() + rec(100, F.MARK, F.MARK_GAME_START) + rec(200, F.SCORE, 1, 0, 1234)
            + rec(210, F.MARK, F.MARK_BALL_END, 1, 1) + rec(300, F.SCORE, 1, 0, 5678)
            + rec(310, F.MARK, F.MARK_GAME_OVER))
    (g,) = F.games(F.parse(blob)[0])
    assert g['start_ms'] == 100 and g['end_ms'] == 310
    assert g['balls'][0]['scores'][0] == 1234 and g['scores'][0] == 5678


def test_mode_marks_carry_their_names_and_crashes_read_as_words():
    """PAD-1787: the runtime names a mode before its start / stop / refused mark; the recorder's own crash and
    hang marks read as words."""
    blob = (session() + text('M', 0, 'multibal') + text('M', 1, 'l') + rec(10, F.MARK, 8, 0, 0)
            + text('R', 0, 'frenzy') + rec(11, F.MARK, 10) + text('M', 0, 'multibal') + text('M', 1, 'l')
            + rec(20, F.MARK, 9) + rec(30, F.MARK, 5, 1, 1) + rec(40, F.MARK, 13, 0, 5, 1)
            + rec(50, F.MARK, 14, 0, 8, 8053) + rec(60, F.MARK, 12, 11, 1, 1))
    (s,) = F.parse(blob)
    marks = [(F.MARKS[e.node], e.text) for e in s.events]
    assert marks == [('mode start', 'multiball'), ('refused', 'frenzy'), ('mode stop', 'multiball'), ('tilt', ''),
                     ('hang', ''), ('hang over', ''), ('crash', '')]
    assert 'M' not in s.texts


def test_lost_frames_reads_as_words():
    e = F.Event(1000, F.FAULT, 8, 0xff, 7, 0x80000000)
    assert 'lost frames' in F.describe(e)


def test_names_come_from_the_title_tables_on_the_pc(tmp_path):
    (tmp_path / 'switch_list.txt').write_text('12 25 8 25 Left Flipper Button\n99 x -1 -1 Nothing\n')
    n = F.names(str(tmp_path))
    assert n['switch'] == {(8, 25): 'Left Flipper Button'}
    e = F.Event(10, F.SWITCH, 8, 25, 1, 0)
    assert F.describe(e, n).endswith('Left Flipper Button: level 1')
    assert F.names('') == {'switch': {}, 'coil': {}}


def test_spike3_cabinet_buttons_and_bridge_read_as_words(tmp_path):
    """PAD-1796: the SPI inputs are node 0x40, named from the title's node 0 index bit + 8; the bridge is 0xff."""
    (tmp_path / 'switch_list.txt').write_text('23 x 0 23 Coin Door Power Interlock\n')
    n = F.names(str(tmp_path))
    e = F.Event(10, F.SWITCH, F.SPI_NODE, 15, 1, 0)
    assert F.describe(e, n).endswith('switch cabinet buttons bit 15 Coin Door Power Interlock: level 1')
    e = F.Event(10, F.FAULT, F.BRIDGE_NODE, 0x41, 3, 0)
    assert 'bridge command 0x41: bad checksum' in F.describe(e)
    assert F.board(8) == 'board 8'


def test_the_shipped_spike3_recorder_is_the_built_one():
    path = B.rec64_path()
    data = open(path, 'rb').read()
    assert hashlib.sha256(data).hexdigest() == B.REC64_SHA256
    assert data[:4] == b'\x7fELF' and data[4] == 2 and data[18:20] == b'\xb7\x00'   # 64-bit ARM
    assert b'libc.so' not in data
    assert len(data) < 96 << 10


def test_the_shipped_recorder_is_the_built_one():
    data = B.rec_bytes()
    assert hashlib.sha256(data).hexdigest() == B.REC_SHA256
    assert data[:4] == b'\x7fELF' and data[4] == 1 and data[18:20] == b'\x28\x00'   # 32-bit ARM
    assert b'libc.so' not in data                                              # needs no library
    assert len(data) < 64 << 10


def test_every_hook_block_loads_the_recorder_first_and_old_cards_still_read():
    for block in (B.HOOK_LINES, B.MENU_HOOK_LINES, B.ALL_HOOK_LINES, B.BT_HOOK_LINES):
        assert B.REC_LINE in block
    stock = '#!/bin/sh\nstart() {\n' + B.RUN_LINE + '\n}\n'
    with_rec = B.monitor_text(stock, False, rec=True)
    assert B.has_block(with_rec, B.HOOK_LINES)
    assert B.monitor_text(stock, False) == stock
    old = stock.replace(B.RUN_LINE, '\n'.join(B.LEGACY_ALL_HOOK_LINES))
    assert B.has_block(old, B.ALL_HOOK_LINES)
    assert B.strip_blocks(old) == stock


def test_the_recorder_comes_with_any_of_its_owners():
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu"))
    import modehook
    assert modehook.DROPBEAR in B.rec_owners() and modehook.BUTTONS_SO in B.rec_owners()   # mode removal's view
    assert not B.rec_wanted(set())
    for owner in B.rec_owners():
        assert B.rec_wanted({owner})
    assert not B.rec_wanted({B.REC_SO})


def flight_game(start_wall=1796176100, shift=5000, mapped=True, named=True, said=()):
    """A record of one game as the runtime and the recorder make it (PAD-1813): the switch map and the game's name
    at its start, the runtime's marks stamped with mode.log's clock (b), the bus levels and edges in the recorder's.
    *said*: the switch ids the runtime calls closed at the start (SWID), as it does once it maps the switches."""
    def mark(ms, what, rid=0, a=0):
        return rec(ms, F.MARK, what, rid, a, ms + shift)
    blob = session()
    if named:
        blob += text('G', 0, 'godzilla') + text('G', 1, '_le 1.16')
    blob += rec(10, F.SWSTATE, 1, 0, 0b0101, 0)               # board 1: bits 0 and 2 high
    blob += rec(20, F.SWITCH, 2, 7, 0)                        # an unmapped switch: left out
    blob += rec(500, F.SWITCH, 1, 3, 1) + rec(600, F.SWITCH, 1, 3, 0)    # Start, in the lead
    if mapped:
        blob += (rec(1000, F.SWMAP, 1, 33, 0) + rec(1000, F.SWMAP, 1, 34, 1 | 4 << 8)
                 + rec(1000, F.SWMAP, 1, 40, 2) + rec(1000, F.SWMAP, 1, 26, 3))
    for sid in said:
        blob += rec(1000, F.SWID, 0, sid, 1)
    blob += mark(1000, F.MARK_GAME_START, 1, start_wall)
    blob += rec(2000, F.SWITCH, 1, 2, 0) + rec(2100, F.SWITCH, 1, 2, 1)
    blob += rec(2500, F.SCORE, 1, 0, 1500) + mark(2600, F.MARK_BALL_END, 1, 1)
    blob += rec(3000, F.SCORE, 1, 0, 2500) + rec(3000, F.SCORE, 2, 0, 7)
    blob += mark(3100, F.MARK_GAME_OVER, 1)
    return blob


def test_a_game_on_the_bus_reads_as_the_runtimes_input_trace():
    s = F.parse(flight_game())[0]
    assert F.game_name(s) == ('godzilla_le', '1.16') and F.clock_shift(s) == 5000
    assert F.switch_ids(s)[(1, 1)] == (34, 4)
    assert F.trace_text(s).splitlines() == [
        '[trace] 6000 ms game 1 start at 1796176100 - godzilla_le 1.16, switches 1..41',
        '[swstate] 6000 ms closed 26',            # active low (polarity 0): bits 0 and 2 high, open; bit 3 low
        '[sw] 5500 ms -26h', '[sw] 5600 ms +26h',  # active high (34): bit 1 low, open
        '[sw] 7000 ms +40h', '[sw] 7100 ms -40h',
        '[trace] 7600 ms ball_end 1 player 1 scores 1500 0 0 0',
        '[trace] 8100 ms game 1 over scores 2500 7 0 0']


def test_without_the_switch_map_the_record_gives_no_trace():
    assert F.trace_text(F.parse(flight_game(mapped=False))[0]) == ''
    unnamed = F.parse(flight_game(named=False))[0]
    assert ' - godzilla_le 1.16,' in F.trace_text(unnamed, 'godzilla_le', '1.16')


def test_the_runtimes_closed_set_stands_for_the_bus_levels_at_the_start():
    """The CPU board's own switches (coin door, service buttons) are on no bus: the runtime says which are closed."""
    lines = F.trace_text(F.parse(flight_game(said=(33, 26)))[0]).splitlines()
    assert lines[1] == '[swstate] 6000 ms closed 26,33'
    assert lines[2:4] == ['[sw] 5500 ms -26h', '[sw] 5600 ms +26h']


def test_the_switch_map_reads_in_words():
    s = F.parse(flight_game())[0]
    lines = [F.describe(e) for e in s.events if e.kind == F.SWMAP]
    assert lines[1].endswith('game switch 34 is board 1 bit 1, closed when high')
    assert lines[0].endswith('game switch 33 is board 1 bit 0, closed when low')
