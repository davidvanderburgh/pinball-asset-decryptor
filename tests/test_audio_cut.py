"""PAD-2161: core.audio_cut, what a project asks every growing Write
(Stern Spike 1/2/3, JJP, Pulp Fiction) to cut to the original's length."""
import os

from pinball_decryptor.core import audio_cut, staged_changes


def test_nothing_ticked_cuts_nothing(tmp_path):
    cut = audio_cut.cut_check(str(tmp_path))
    assert not cut("audio/idx0001.wav")
    assert audio_cut.cut_check(None)("x.wav") is False
    assert audio_cut.cut_rels("") == set()


def test_the_box_cuts_every_sound(tmp_path):
    staged_changes.save(str(tmp_path), {"audio_cut": True})
    assert audio_cut.cut_all(str(tmp_path))
    assert audio_cut.cut_check(str(tmp_path))("anything.wav")


def test_one_sound_ticked_either_slash(tmp_path):
    staged_changes.save(str(tmp_path),
                        {"audio_cut_rels": ["data\\pfsndui\\a.wav"]})
    cut = audio_cut.cut_check(str(tmp_path))
    assert cut("data/pfsndui/a.wav") and cut("data\\pfsndui\\a.wav")
    assert not cut("data/pfsndui/b.wav")


def test_an_unreadable_file_asks_for_nothing(tmp_path):
    with open(os.path.join(str(tmp_path), ".staged_changes.json"), "w") as f:
        f.write("{not json")
    assert not audio_cut.cut_all(str(tmp_path))
    assert audio_cut.cut_rels(str(tmp_path)) == set()
