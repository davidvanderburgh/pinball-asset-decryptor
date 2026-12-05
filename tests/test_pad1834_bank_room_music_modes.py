"""PAD-1834: songs of different music modes never play at the same time, so the machine's memory
check beside a long song counts only the banks that can play with it.

David's Godzilla card (2026-12-02) was refused: "Idx0644.wav's file for mode 2 (Orch) is too long
for this card ... at most 42 MB here (this one needs 49 MB)", the sum counting the banks of the
other music modes' songs too, though only the picked mode's songs ever play.

Fast, no card and no firmware (the PAD-606 / PAD-880 planner fixtures).
"""
import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import sound_modes as SMo
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec

MB = 1_000_000


def _plan(monkeypatch, tmp_path, mode_of):
    img = _image(tmp_path)
    sizes = {i: (20 - i) * MB for i in range(1, 11)}      # ten songs, 19 MB down to 10 MB
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8} for i in sizes]
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    audio_edits = {i: "C:/proj/sounds/idx%04d.wav" % i for i in grows}
    frags = {i: [({"rel": "sounds/idx%04d.wav" % i, "mode": mode_of(i), "host": i, "name": "Song %d" % i},
                  500 + i)] for i in grows}
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(SB, "BANK_SLICE", 5 * MB)         # every song a bank of its own
    monkeypatch.setattr(SB, "MAPPED_MAX", 100 * MB)       # all ten together (145 MB) do not fit
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(11)), 11,
                                                    0x9000, 0))
    return E._plan_sound_banks(
        "game", str(img), params, audio_edits, grows, {}, [], _Reader(), None, None,
        lambda *a: None, sm_frags=frags)


def test_songs_of_two_music_modes_are_not_counted_together(monkeypatch, tmp_path):
    # mode 2's five songs come to 75 MB, mode 3's to 70 MB: each fits alone
    plan, _e, _g = _plan(monkeypatch, tmp_path, lambda i: 2 + i % 2)
    assert plan is not None and len(plan.banks) == 10


def test_songs_of_one_music_mode_still_count_together(monkeypatch, tmp_path):
    with pytest.raises(E.SoundRoomError) as got:
        _plan(monkeypatch, tmp_path, lambda i: 2)
    assert "too long for this card" in str(got.value)


def test_a_song_of_any_mode_counts_beside_every_one(monkeypatch, tmp_path):
    # a file in attract plays whatever mode is picked: it still counts beside mode 2's and mode 3's
    with pytest.raises(E.SoundRoomError):
        _plan(monkeypatch, tmp_path, lambda i: SMo.attract_mode(1) if i <= 4 else 2 + i % 2)


def test_the_music_mode_a_sound_plays_in():
    assert [SMo.only_in_music_mode(m) for m in (1, 2, 8, 9)] == [None, 2, 8, 9]     # PAD-1908: 9 up is a combined mode
    assert SMo.only_in_music_mode(SMo.mode_turn(3, 2)) == 3
    assert SMo.only_in_music_mode(SMo.coop_mode(SMo.INTRO_MODE, 4)) == 4
    assert SMo.only_in_music_mode(SMo.coop_mode(SMo.INTRO_MODE, 1)) is None
    for m in (SMo.attract_mode(1), SMo.turn_mode(2), SMo.shot_mode(1), SMo.INTRO_MODE):
        assert SMo.only_in_music_mode(m) is None
