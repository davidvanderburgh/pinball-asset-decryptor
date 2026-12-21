"""A card's own music mode files go back on as the card plays them (Simon, 2026-12-21).

"Ok - I understand that when the modder writes the original audio onto the card it will compact and lose SOME
information in the process. However once that has happened the person who later extracts the card, changes -- say
some graphics and then writes his new version - there is no reason why the end result should be any different to the
first version."

An Extract copies each music mode file (files in turn, jukebox songs, attract flipper sounds, sounds on shots) out of
the card's own records; a Write then took each as a new file - band-limited, levelled and faded again - so every
rewrite lost a little more. The Extract now records each such file (sound_modes.CARD_FILES) and, while it and its
loudness offset are unchanged, the Write encodes it as it is (engine._LEVEL_ASIS), as it already did the longer game
sounds an Extract brings back (PAD-2060).
"""
import os

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import media_share as MS
from pinball_decryptor.plugins.stern import sound_modes as SMo
from tests.test_pad608_music_files_in_banks import CALL, TUNE


def test_a_card_file_is_as_is_until_it_changes(tmp_path):
    proj = tmp_path / "proj"
    f = proj / MS.MUSIC_DIR / "Tune.wav"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"RIFF as the card plays it")
    SMo.remember_card_files(str(proj), {str(f): {0, 3}})
    assert SMo.card_file_as_is(str(proj), str(f), 0)
    assert SMo.card_file_as_is(str(proj), str(f), 3)
    assert not SMo.card_file_as_is(str(proj), str(f), 5)               # a new loudness: made again
    assert not SMo.card_file_as_is(str(proj), str(f), 0, eq={"hp": 200})  # an EQ of its own: made again
    f.write_bytes(b"RIFF edited by the user")
    assert not SMo.card_file_as_is(str(proj), str(f), 0)               # other bytes: made again
    other = tmp_path / "mine.wav"
    other.write_bytes(b"RIFF someone's own")
    assert not SMo.card_file_as_is(str(proj), str(other), 0)
    assert not SMo.card_file_as_is(str(tmp_path / "none"), str(other), 0)


def test_the_extract_records_the_files_it_copies_out_of_the_card(tmp_path):
    proj = tmp_path / "proj"
    (proj / "audio").mkdir(parents=True)
    (proj / "audio" / "idx2241 - SE GZ MX TUNE 16.wav").write_bytes(b"RIFF tune")
    (proj / "audio" / "idx1239.wav").write_bytes(b"RIFF call")
    (proj / "audio" / "idx0900.wav").write_bytes(b"RIFF mode two on the card")
    (proj / "audio" / "idx0901.wav").write_bytes(b"RIFF call in turn")
    m = SMo.clean({"names": ["", "Orchestral"], "slots": {TUNE: {"2": "C:/x/Tune.wav"}},
                   "turns": {CALL: ["C:/x/B.wav"]}, "levels": {TUNE: {"2": 4}}})
    used = [{"rel": TUNE, "slot": 2241, "mode": 2, "host": 900, "db": 4, "lines": 4},
            {"rel": CALL, "slot": 1239, "mode": SMo.turn_mode(2), "host": 901, "db": None, "lines": 1}]
    cfg = SMo.cfg_text(0, 2, [], False, record=SMo.card_record(m, used))
    record, left = MS.music_from_card(str(proj), cfg)
    assert left == []
    tune = record["slots"][TUNE]["2"]
    turn = next(iter(record["slots"][CALL].values()))     # the slot's one file in turn
    rec = SMo.card_files(str(proj))
    assert rec[MS.MUSIC_DIR + "/Tune.wav"]["db"] == [4]
    assert SMo.card_file_as_is(str(proj), tune, 4)
    assert SMo.card_file_as_is(str(proj), turn, 0)
    assert not SMo.card_file_as_is(str(proj), tune, 0)


def test_the_write_encodes_an_unchanged_card_file_as_it_is(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern.spike2.emulator import BLOCK
    from tests.test_pad494_sound_modes import BOC, _p, _wav
    (tmp_path / MS.MUSIC_DIR).mkdir()
    card = tmp_path / MS.MUSIC_DIR / "from the card.wav"
    _wav(card, 2.0)
    mine = tmp_path / "mine.wav"
    _wav(mine, 2.0)
    SMo.remember_card_files(str(tmp_path), {str(card): {0}})
    monkeypatch.setattr(SMo, "convert", lambda project, rel, mode, src, log=None, eq=None: src)
    params = [_p(2095, 44100 + BLOCK), _p(10, 3 * 44100 + BLOCK), _p(11, 3 * 44100 + BLOCK)]
    m = SMo.clean({"slots": {BOC: {"2": str(card), "3": str(mine)}}})
    _edits, _grows, used = E._sound_modes_grow(str(tmp_path), params, {}, {}, m, lambda t, lvl="info": None)
    ref = {u["mode"]: u["level_ref"] for u in used}
    assert E._asis_ref(ref[2]) and E._wav_ref(ref[2]) == os.path.abspath(str(card))
    assert not isinstance(ref[3], str)                     # someone's own file: levelled to its slot as always
    # the encode routes read the reference as "as it is"
    assert E._level_ref_render(None, {}, {"idx": 1}, ref[2], None) is E._AS_IS
