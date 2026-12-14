"""PAD-2099: Cactus Canyon's end-of-game music can differ from Gold Mine's.

pin's game_over_music_proc plays music command 8, the Gold Mine Multiball
song, so a new Gold Mine song was also heard at the end of every game.
Extract now writes the end-of-game music as a WAV of its own (a copy of the
Gold Mine song); when it differs from the song Gold Mine plays, Write adds a
record for it to usb.so, a command (0x8B) playing it to i2c.so, and points
pin's end-of-game routine at that command.  Proven on the CGC rig: Gold Mine
a 1 kHz tone, the end-of-game WAV 600 Hz; the stock Write ended the game on
1 kHz, this one on 600 Hz.
"""

import os
import struct
import wave

import pytest

from pinball_decryptor.plugins.cgc import cc_usb_audio as U
from pinball_decryptor.plugins.cgc import pipeline as cgc_pipeline

from tests.test_cgc_cactus_canyon import _Exec, _bank, _tone, _wav
from tests.test_pad2095_cc_sound_scripts import _i2c, _op, _play

GM = "mu_DCS0008_GoldMineMultiballLIM.wav"
GO = "0002_" + U.GAME_OVER_NAME


def _pin(imm=U.GOLD_MINE_CMD):
    proc = bytearray(U._GAME_OVER_PROC)
    proc[U._GAME_OVER_IMM] = imm
    return b"\x00" * 64 + bytes(proc) + b"\xff" * 64


def _gold_mine_script(rec, frames):
    return (b"\x01\x00" + _op(0, 0x07, 0, 60) + _op(0, 0x0E, 0)
            + _play(0, 0, rec) + _op(frames, 0x0F) + _op(0, 0x00, 0))


def _project(tmp_path, gold=None, game_over="stock"):
    """A project of a two-record bank (a callout, the Gold Mine song as
    record 1), command 8 playing record 1, a pin Write can patch, and its
    new_audio/ as Extract writes it; *gold* and *game_over* then replace the
    Gold Mine WAV and the end-of-game WAV (None deletes the latter)."""
    stock = [("callout.wav", _tone(4000, 3)), (GM, _tone(9000, 5))]
    card = _bank(tmp_path, stock)
    a = tmp_path / "assets"
    (a / "ccdata").mkdir(parents=True)
    (a / "ccdata" / "usb.so").write_bytes(open(card, "rb").read())
    scripts = [b"\x01\x00" + _op(0, 0x00, 0)] * 8 + [
        _gold_mine_script(1, U.frames_for(9000))]
    (a / "ccdata" / "i2c.so").write_bytes(_i2c(scripts))
    (a / "pin").write_bytes(_pin())
    na = a / "new_audio"
    assert U.extract_usb_audio(str(a / "ccdata" / "usb.so"), str(na),
                               game_over=True) == 3
    if gold is not None:
        _wav(na / f"0001_{GM}", gold)
    if game_over is None:
        os.remove(na / GO)
    elif game_over != "stock":
        _wav(na / GO, game_over)
    return card, a


def _script(i2c, cmd):
    off = struct.unpack_from("<4096I", i2c, 0)[cmd]
    if off == 0xFFFFFFFF:
        return None
    start = U.SCRIPT_TABLE + off
    end = next(e for s, e in U._script_spans(i2c) if s == start)
    return [(w, op, a) for _p, w, op, a in U._script_ops(i2c, start, end)]


def _plays(script):
    return [int.from_bytes(a[1:4], "big") for _w, op, a in script if op == 1]


def _write(a):
    logs = []
    cgc_pipeline._repack_modified_cc_assets(
        str(a), log=lambda m, level="info": logs.append((level, m)))
    return logs


def test_extract_writes_the_game_over_music_as_the_gold_mine_song(tmp_path):
    pytest.importorskip("numpy")
    _card, a = _project(tmp_path)
    with wave.open(str(a / "new_audio" / GO)) as w:
        assert w.readframes(w.getnframes()) == _tone(9000, 5)
    import json
    tracks = json.load(open(a / "new_audio" / "manifest.json"))["tracks"]
    assert tracks[-1]["index"] == 2 and tracks[-1]["name"] == U.GAME_OVER_NAME


def test_extract_without_a_patchable_pin_writes_no_extra_wav(tmp_path):
    pytest.importorskip("numpy")
    card = _bank(tmp_path, [(GM, _tone(900, 5))])
    out = tmp_path / "na"
    assert U.extract_usb_audio(card, str(out)) == 1
    assert not list(out.glob("*GameOver*"))
    assert U.game_over_patch_state(b"\x00" * 200) == ""
    assert U.game_over_patch_state(_pin(0x33)) == ""


def test_new_gold_mine_song_leaves_the_game_ending_on_the_old_one(tmp_path):
    # ZAPPIN's case: only the Gold Mine WAV was replaced.
    pytest.importorskip("numpy")
    _card, a = _project(tmp_path, gold=_tone(20000, 7))
    logs = _write(a)
    dec = U.decode_usb_so(str(a / "ccdata" / "usb.so"))
    assert struct.unpack_from("<I", dec, 0)[0] == 3
    assert U.game_over_record(dec) == 2
    assert U._record_pcm(dec, 1) == _tone(20000, 7)
    assert U._record_pcm(dec, 2) == _tone(9000, 5)
    assert U._record_pcm(dec, 0) == _tone(4000, 3)
    i2c = (a / "ccdata" / "i2c.so").read_bytes()
    assert _plays(_script(i2c, 8)) == [1]
    assert (U.frames_for(20000), 0x0F) in [(w, op) for w, op, _ in
                                           _script(i2c, 8)]
    go = _script(i2c, U.GAME_OVER_CMD)
    assert _plays(go) == [2]
    assert (U.frames_for(9000), 0x0F) in [(w, op) for w, op, _ in go]
    assert U.game_over_patch_state((a / "pin").read_bytes()) == "patched"
    assert any("end of the game now plays new_audio/" + GO in m
               for _, m in logs)
    # Written again with the same WAVs: nothing changes.
    before = {p: (a / p).read_bytes()
              for p in ("pin", "ccdata/i2c.so", "ccdata/usb.so")}
    _write(a)
    assert all((a / p).read_bytes() == b for p, b in before.items())


def test_a_new_game_over_song_is_played_to_its_own_length(tmp_path):
    pytest.importorskip("numpy")
    _card, a = _project(tmp_path, game_over=_tone(30000, 11))
    _write(a)
    dec = U.decode_usb_so(str(a / "ccdata" / "usb.so"))
    assert U._record_pcm(dec, 1) == _tone(9000, 5)       # Gold Mine stock
    assert U._record_pcm(dec, 2) == _tone(30000, 11)
    i2c = (a / "ccdata" / "i2c.so").read_bytes()
    assert (U.frames_for(30000), 0x0F) in [
        (w, op) for w, op, _ in _script(i2c, U.GAME_OVER_CMD)]
    assert (U.frames_for(9000), 0x0F) in [(w, op) for w, op, _ in
                                          _script(i2c, 8)]
    assert U.game_over_patch_state((a / "pin").read_bytes()) == "patched"


@pytest.mark.parametrize("case", ["no wav", "same song", "all stock"])
def test_no_split_when_the_game_over_music_follows_gold_mine(tmp_path, case):
    pytest.importorskip("numpy")
    new = _tone(20000, 7)
    gold, game_over = {"no wav": (new, None), "same song": (new, new),
                       "all stock": (None, "stock")}[case]
    _card, a = _project(tmp_path, gold=gold, game_over=game_over)
    i2c = (a / "ccdata" / "i2c.so").read_bytes()
    _write(a)
    dec = U.decode_usb_so(str(a / "ccdata" / "usb.so"))
    assert struct.unpack_from("<I", dec, 0)[0] == 2
    assert _script((a / "ccdata" / "i2c.so").read_bytes(),
                   U.GAME_OVER_CMD) is None
    assert (a / "pin").read_bytes() == _pin()
    if case == "all stock":
        assert (a / "ccdata" / "i2c.so").read_bytes() == i2c


def test_an_unknown_pin_keeps_the_game_ending_on_gold_mine(tmp_path):
    pytest.importorskip("numpy")
    _card, a = _project(tmp_path, gold=_tone(20000, 7))
    (a / "pin").write_bytes(b"\x00" * 300)
    logs = _write(a)
    assert (a / "pin").read_bytes() == b"\x00" * 300
    assert any(level == "warning" and "plays the Gold Mine Multiball song"
               in m for level, m in logs)


def test_a_full_card_drops_the_split_and_unpatches_pin(tmp_path):
    pytest.importorskip("numpy")
    card, a = _project(tmp_path, gold=_tone(20000, 7))
    stock_i2c = (a / "ccdata" / "i2c.so").read_bytes()
    _write(a)
    card_i2c = tmp_path / "card_i2c.so"
    card_i2c.write_bytes(stock_i2c)
    card_pin = tmp_path / "card_pin"
    card_pin.write_bytes(_pin())
    p = cgc_pipeline.WritePipeline.__new__(cgc_pipeline.WritePipeline)
    p.assets_dir = str(a)
    p.executor = _Exec({"/home/debian/pin/ccdata/usb.so": card,
                        "/home/debian/pin/ccdata/i2c.so": str(card_i2c),
                        "/home/debian/pin/pin": str(card_pin)},
                       cgc_pipeline.CC_BANK_HEADROOM)
    logs = []
    p._log = lambda m, level="info": logs.append(m)
    p._fit_cc_bank("inner.img", {"ccdata/usb.so": str(a / "ccdata/usb.so"),
                                 "ccdata/i2c.so": str(a / "ccdata/i2c.so"),
                                 "pin": str(a / "pin")}, "/home/debian/pin")
    dec = U.decode_usb_so(str(a / "ccdata" / "usb.so"))
    assert struct.unpack_from("<I", dec, 0)[0] == 2
    assert (a / "ccdata" / "i2c.so").read_bytes() == stock_i2c
    assert (a / "pin").read_bytes() == _pin()
    assert any("end of the game plays the Gold Mine" in m for m in logs)


def test_the_new_command_is_free_in_the_stock_scripts():
    # 0x8B: no script in cc113's i2c.so; the copy goes after the last one.
    stock = _i2c([b"\x01\x00" + _op(0, 0x00, 0)] * 8
                 + [_gold_mine_script(5, 100)])
    new = U.add_game_over_script(stock, 6, 5, 100, 150)
    assert new[U.SCRIPT_TABLE:len(stock)] == stock[U.SCRIPT_TABLE:]
    assert _plays(_script(new, U.GAME_OVER_CMD)) == [6]
    assert U.add_game_over_script(new, 6, 5, 100, 150) == new
