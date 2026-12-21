"""PR #100 review: a music mode file under a loudness row (PAD-1909) is never put back on as it is.

A row's file is built with the row's default and its room to turn up on top, which the runtime takes back off
(sounds.cfg ``mgain`` / ``mroom``). An Extract's copy of one carries that boost, and a Write under a row adds it, so
neither may skip the level fit: the file is made again as before PR #100.
"""
import os

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import media_share as MS
from pinball_decryptor.plugins.stern import sound_modes as SMo
from tests.test_pad608_music_files_in_banks import TUNE


def test_card_gain_built_reads_the_loudness_lines():
    assert not SMo.card_gain_built("")
    assert not SMo.card_gain_built("smode\t1\n")
    assert SMo.card_gain_built("smode\t1\nmgain\t2\t13\t13\n")
    assert SMo.card_gain_built("mroom\t1\t900\t6\n")


def _card(proj, extra=""):
    (proj / "audio").mkdir(parents=True)
    (proj / "audio" / "idx2241 - SE GZ MX TUNE 16.wav").write_bytes(b"RIFF tune")
    (proj / "audio" / "idx0900.wav").write_bytes(b"RIFF mode two on the card")
    m = SMo.clean({"names": ["", "Orchestral"], "slots": {TUNE: {"2": "C:/x/Tune.wav"}}})
    used = [{"rel": TUNE, "slot": 2241, "mode": 2, "host": 900, "db": 0, "lines": 4}]
    return SMo.cfg_text(0, 2, [], False, record=SMo.card_record(m, used)) + extra


def test_an_extract_of_a_card_with_loudness_rows_records_no_file(tmp_path):
    plain, rows = tmp_path / "plain", tmp_path / "rows"
    rec, _left = MS.music_from_card(str(plain), _card(plain))
    assert SMo.card_file_as_is(str(plain), rec["slots"][TUNE]["2"], 0)
    rec, _left = MS.music_from_card(str(rows), _card(rows, "mgain\t2\t13\t13\nmroom\t2\t900\t6\n"))
    assert rec["slots"][TUNE]["2"]                        # still brought back to the Audio tab
    assert SMo.card_files(str(rows)) == {}
    assert not SMo.card_file_as_is(str(rows), rec["slots"][TUNE]["2"], 0)


def test_a_write_with_a_loudness_row_levels_a_card_file_again(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern.spike2.emulator import BLOCK
    from tests.test_pad494_sound_modes import BOC, _p, _wav
    (tmp_path / MS.MUSIC_DIR).mkdir()
    card = tmp_path / MS.MUSIC_DIR / "from the card.wav"
    _wav(card, 2.0)
    SMo.remember_card_files(str(tmp_path), {str(card): {0}})
    monkeypatch.setattr(SMo, "convert", lambda project, rel, mode, src, log=None, eq=None: src)
    params = [_p(2095, 44100 + BLOCK), _p(10, 3 * 44100 + BLOCK), _p(11, 3 * 44100 + BLOCK)]

    def ref(rows):
        m = SMo.clean({"slots": {BOC: {"2": str(card)}}})
        if rows:
            m.gain_rows = set(rows)
        _e, _g, used = E._sound_modes_grow(str(tmp_path), params, {}, {}, m, lambda t, lvl="info": None)
        return next(u["level_ref"] for u in used if u["mode"] == 2)

    assert E._asis_ref(ref(())) and E._wav_ref(ref(())) == os.path.abspath(str(card))
    assert not E._asis_ref(ref({2}))                     # mode 2's row: built at its default and room again
    assert E._asis_ref(ref({3}))                         # another mode's row leaves it as it is
