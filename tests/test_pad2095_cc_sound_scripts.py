"""PAD-2095: a longer Cactus Canyon sound plays to its end.

The remake plays every sound from a command script in ccdata/i2c.so: a
table of 4096 offsets, then scripts of (16-bit big-endian wait in frames,
op, operands).  A song's script waits the stock song's length and loops
(or moves on), so a longer replacement was started over at the old length.
Write now moves each script on by the sound's change.  Proven on the CGC
rig: the shooter-lane loop given a 5 s tail restarted every 7.7 s with the
stock scripts and every 12.7 s, tail heard, with the retimed ones.
"""

import os
import struct

import pytest

from pinball_decryptor.plugins.cgc import cc_usb_audio as U
from pinball_decryptor.plugins.cgc import pipeline as cgc_pipeline

from tests.test_cgc_cactus_canyon import _Exec, _bank, _tone, _wav


def _op(wait, op, *args):
    return struct.pack(">HB", wait, op) + bytes(args)


def _play(wait, ch, rec, rep=1):
    return _op(wait, 0x01, ch, *rec.to_bytes(3, "big"), rep)


def _i2c(scripts):
    """An i2c.so: command n -> scripts[n] (bytes, with its 2-byte header)."""
    table = [0xFFFFFFFF] * 4096
    body = b""
    for n, s in enumerate(scripts):
        table[n] = len(body)
        body += s
    return struct.pack("<4096I", *table) + body


def _waits(data, n):
    start, end = U._script_spans(data)[n]
    return [(w, op) for _p, w, op, _a in U._script_ops(data, start, end)]


# The stock main-play song: mix, loop, play record 3, wait it out, loop back.
SONG = (b"\x01\x00" + _op(0, 0x07, 0, 60) + _op(0, 0x0E, 0)
        + _play(0, 0, 3) + _op(5947, 0x0F) + _op(0, 0x00, 0))
# The shooter-lane loop: its wait split over four deferred starts.
LANE = (b"\x01\x00" + _op(0, 0x0E, 0) + _play(0, 0, 2)
        + _op(251, 0x05, 0) * 4 + _op(0, 0x0F) + _op(0, 0x00, 0))


def test_a_longer_song_is_waited_out_and_back_again():
    stock = _i2c([SONG])
    new, retimed, capped = U.retime_scripts(stock, {3: (5947, 7900)})
    assert retimed == [3] and capped == []
    assert (7900, 0x0F) in _waits(new, 0)
    assert sum(a != b for a, b in zip(new, stock)) <= 2      # one wait only
    back, *_ = U.retime_scripts(new, {3: (7900, 5947)})
    assert back == stock


def test_a_longer_loop_restarts_when_it_ends():
    new, *_ = U.retime_scripts(_i2c([LANE]), {2: (1001, 1653)})
    w = _waits(new, 0)
    assert [x for x, op in w if op == 0x05] == [251] * 4
    assert (652, 0x0F) in w                  # 1004 + 652: the loop's new end


def test_a_shorter_sound_takes_off_the_last_waits_first():
    new, *_ = U.retime_scripts(_i2c([LANE]), {2: (1001, 700)})
    w = [x for x, op in _waits(new, 0) if op in (0x05, 0x0F)]
    assert w == [251, 251, 201, 0, 0] and sum(w) == 1004 - 301


def test_only_the_sounds_own_channel_cuts_it():
    # Another channel's play does not end the sound; its own channel's does.
    s = (b"\x01\x00" + _play(0, 0, 5) + _play(10, 1, 6) + _play(90, 0, 7)
         + _op(0, 0x00, 0))
    new, *_ = U.retime_scripts(_i2c([s]), {5: (100, 150)})
    assert [x for x, _ in _waits(new, 0)] == [0, 10, 140, 0]


def test_a_repeated_play_moves_on_by_each_repeat():
    s = b"\x01\x00" + _play(0, 0, 4, rep=2) + _op(200, 0x02, 0) + _op(0, 0, 0)
    new, *_ = U.retime_scripts(_i2c([s]), {4: (100, 130)})
    assert _waits(new, 0)[1] == (260, 0x02)


def test_a_wait_stops_at_the_16_bit_limit_and_forever_stays():
    s_long = b"\x01\x00" + _play(0, 0, 3) + _op(5947, 0x0F) + _op(0, 0, 0)
    s_hold = b"\x01\x00" + _play(0, 0, 3) + _op(0xFFFF, 0x02, 0) + _op(0, 0, 0)
    new, retimed, capped = U.retime_scripts(_i2c([s_long, s_hold]),
                                            {3: (5947, 90000)})
    assert capped == [3]
    assert _waits(new, 0)[1] == (0xFFFE, 0x0F)
    assert _waits(new, 1)[1] == (0xFFFF, 0x02)


def test_other_commands_and_sounds_are_left_alone():
    other = b"\x02\x00\x12\x34\x56"          # not a script (type 02)
    stock = _i2c([SONG, other, LANE])
    new, retimed, _ = U.retime_scripts(stock, {3: (5947, 6000)})
    assert retimed == [3]
    assert _waits(new, 2) == _waits(stock, 2)
    assert U.retime_scripts(stock, {})[0] == stock
    assert U.frame_changes([1, 2, 3], [1, 5, 3]) == {1: (2, 5)}


def test_an_unknown_op_is_refused():
    with pytest.raises(U.UsbAudioError):
        U.retime_scripts(_i2c([b"\x01\x00" + _op(0, 0x55)]), {0: (1, 2)})


def _assets(tmp_path, song):
    stock = [("a.wav", _tone(4000, 3)), ("music.wav", _tone(9000, 5))]
    card = _bank(tmp_path, stock)
    assets = tmp_path / "assets"
    (assets / "ccdata").mkdir(parents=True)
    (assets / "new_audio").mkdir()
    (assets / "ccdata" / "usb.so").write_bytes(open(card, "rb").read())
    frames = U.frames_for(9000)
    script = (b"\x01\x00" + _op(0, 0x0E, 0) + _play(0, 0, 1)
              + _op(frames, 0x0F) + _op(0, 0, 0))
    i2c = _i2c([script])
    (assets / "ccdata" / "i2c.so").write_bytes(i2c)
    _wav(assets / "new_audio" / "0001_music.wav", song)
    return card, assets, i2c


def test_write_moves_the_script_on_with_the_longer_song(tmp_path):
    pytest.importorskip("numpy")
    card, assets, stock = _assets(tmp_path, _tone(27000, 13))
    logs = []
    cgc_pipeline._repack_modified_cc_assets(
        str(assets), log=lambda m, level="info": logs.append((level, m)))
    new = (assets / "ccdata" / "i2c.so").read_bytes()
    assert (U.frames_for(27000), 0x0F) in _waits(new, 0)
    assert any("plays 1 changed sound(s) to their new length" in m
               for _, m in logs)
    # Built again with the same WAV: nothing moves twice.
    cgc_pipeline._repack_modified_cc_assets(str(assets))
    assert (assets / "ccdata" / "i2c.so").read_bytes() == new


def test_write_with_the_stock_sounds_leaves_the_scripts(tmp_path):
    pytest.importorskip("numpy")
    card, assets, stock = _assets(tmp_path, _tone(9000, 5))
    cgc_pipeline._repack_modified_cc_assets(str(assets))
    assert (assets / "ccdata" / "i2c.so").read_bytes() == stock


def test_a_full_card_puts_the_stock_scripts_back(tmp_path):
    # No room for the longer bank: every sound is cut to its stock length,
    # so the card's own scripts must go with them.
    pytest.importorskip("numpy")
    card, assets, stock = _assets(tmp_path, _tone(27000, 13))
    cgc_pipeline._repack_modified_cc_assets(str(assets))
    built = str(assets / "ccdata" / "usb.so")
    i2c = str(assets / "ccdata" / "i2c.so")
    card_i2c = tmp_path / "card_i2c.so"
    card_i2c.write_bytes(stock)
    p = cgc_pipeline.WritePipeline.__new__(cgc_pipeline.WritePipeline)
    p.assets_dir = str(assets)
    p.executor = _Exec({"/home/debian/pin/ccdata/usb.so": card,
                        "/home/debian/pin/ccdata/i2c.so": str(card_i2c)},
                       cgc_pipeline.CC_BANK_HEADROOM)
    p._log = lambda m, level="info": None
    p._fit_cc_bank("inner.img", {"ccdata/usb.so": built,
                                 "ccdata/i2c.so": i2c}, "/home/debian/pin")
    assert os.path.getsize(built) == os.path.getsize(card)
    assert open(i2c, "rb").read() == stock


def test_extract_help_says_new_audio_is_every_sound():
    src = open(cgc_pipeline.__file__, encoding="utf-8").read()
    assert "every sound the game plays" in src
    assert "does not play them" in src
    assert "ADDED music" not in src
