"""PAD-1783: a sound bank keeps its number from one build to the next.

A sound's id is its bank's number and its record there (0x50000 = image-sc05.bin's
record 0), and every mode's ``.assets`` and ``sounds.cfg`` name those ids.  The
banks were numbered in list order, the songs in a bank of their own longest
first, so a Heisei card with one video mode's music changed moved every later
song along one bank: 30 banks of 38 MB and every mode's files went to the
machine again for the one change.  The build before's numbers are now kept in
the project's sound plan and given back to the same banks.

Fast, no card and no firmware (the PAD-606 planner fixtures).
"""
import json

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import bank_reuse as BR
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec

MB = 1_000_000


# ---- the matching alone --------------------------------------------------------------------
def test_each_bank_gets_the_number_of_the_bank_it_shares_most_with():
    was = [[[1], [2]], [[3]], [[4], [5]]]
    now = [[[9]], [[4], [5], [6]], [[1], [2]]]           # a new bank first, one grown
    assert BR.kept_categories(now, was, [4, 5, 6], lambda c: True) == [None, 6, 4]


def test_a_number_no_longer_free_or_no_plan_is_numbered_afresh():
    was, cats = [[[1]], [[2]]], [4, 5]
    assert BR.kept_categories([[[1]], [[2]]], was, cats, lambda c: c != 5) == [4, None]
    assert BR.kept_categories([[[1]]], was, [], lambda c: True) == [None]
    assert BR.kept_categories([[[1]]], None, None, lambda c: True) == [None]
    # a plan whose numbers do not match its banks is not trusted
    assert BR.kept_categories([[[1]]], was, [4], lambda c: True) == [None]


def test_two_banks_never_take_one_number():
    was = [[[1], [2]]]
    assert BR.kept_categories([[[1]], [[2]]], was, [7], lambda c: True) == [7, None]


# ---- two builds through the planner --------------------------------------------------------
def _plan(monkeypatch, tmp_path, sizes, keep):
    """One build's bank plan for *sizes* (``{idx: bytes}``), every song a bank of its own;
    *keep*: the project folder the sound plan is kept in (None: none kept)."""
    img = _image(tmp_path)
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8} for i in sizes]
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    audio_edits = {i: "C:/proj/audio/idx%04d - SONG %d.wav" % (i, i) for i in grows}
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(SB, "BANK_SLICE", 5 * MB)
    monkeypatch.setattr(SB, "MAPPED_MAX", 400 * MB)
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(13)), 13,
                                                    0x9000, 0))
    E._sound_plan_begin(keep)
    try:
        plan = E._plan_sound_banks(
            "game", str(img), params, audio_edits, grows, dict(grows), [], _Reader(), None,
            None, lambda t, *a: None, game_sids={i: 500 + i for i in grows})
        E._sound_plan_save()
    finally:
        E._sound_plan_end()
    return {e.idx: int(c) for c, g in plan[0].banks for e in g}


SONGS = {i: (20 - i) * MB for i in range(1, 11)}          # 19 MB down to 10 MB


def test_a_song_that_grows_past_the_others_moves_no_other_song(monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    first = _plan(monkeypatch, tmp_path, SONGS, str(proj))
    grown = {**SONGS, 10: 25 * MB}                # now the longest of them all
    # (as it was: numbered afresh, every song before it moves along one bank)
    fresh = _plan(monkeypatch, tmp_path, grown, None)
    assert sum(fresh[i] != first[i] for i in SONGS) == len(SONGS)
    again = _plan(monkeypatch, tmp_path, grown, str(proj))
    assert again == first
    saved = json.loads((proj / E._SOUND_PLAN_FILE).read_text(encoding="utf-8"))
    assert sorted(saved["cats"]) == saved["cats"] == sorted(first.values())


def test_a_song_taken_out_and_one_added_leave_the_others_alone(monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    first = _plan(monkeypatch, tmp_path, SONGS, str(proj))
    fewer = {i: n for i, n in SONGS.items() if i != 3}
    fewer[11] = 30 * MB
    again = _plan(monkeypatch, tmp_path, fewer, str(proj))
    assert all(again[i] == first[i] for i in fewer if i in first)
    # the new song takes a number no kept bank holds
    assert again[11] not in {first[i] for i in fewer if i in first}
    assert len(set(again.values())) == len(again)


def test_a_plan_saved_before_the_numbers_were_kept_still_builds(monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    first = _plan(monkeypatch, tmp_path, SONGS, str(proj))
    path = proj / E._SOUND_PLAN_FILE
    d = json.loads(path.read_text(encoding="utf-8"))
    del d["cats"]
    path.write_text(json.dumps(d), encoding="utf-8")
    again = _plan(monkeypatch, tmp_path, SONGS, str(proj))
    assert again == first
