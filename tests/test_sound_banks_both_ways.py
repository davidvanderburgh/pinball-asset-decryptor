"""Sound banks: bigger banks AND the moved fragment table together.

Simon (DragonRR): a Heisei 2.3.3C card PAD wrote itself, extracted and written back with no change,
was refused with "The music modes' files and the longer sounds need 54 sound banks on this card,
and image.bin can name only 71 more". Each way of making room was tried on its own - banks made
bigger (PAD-1089) against the room beside the fragment table, and the table moved to image.bin's
end (PAD-1715) at the first bank size - and never the two together, which fits.

Fast, no card and no firmware (the PAD-1089 planner fixture).
"""
import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad1089_banks_past_header_room import _plan

MB = 1_000_000


def test_bigger_banks_and_the_moved_table_together(monkeypatch, tmp_path):
    # ten songs (145 MB): the header names 2 beside its table (too few even at the biggest banks),
    # 6 with the table moved (too few at the first bank size, one song a bank)
    monkeypatch.setattr(SB, "moved_table_room", lambda head: 6)
    plan, logged = _plan(monkeypatch, tmp_path, 400 * MB, room=2)
    banks = plan[0].banks
    assert 2 < len(banks) <= 6
    # every song still in a bank, each once
    assert sorted(e.idx for _c, g in banks for e in g) == list(range(1, 11))
    assert [t for t in logged if "the table moves to image.bin's end" in t
            and "made up to" in t]


def test_still_refused_when_even_both_ways_cannot_fit(monkeypatch, tmp_path):
    # 160 MB beside image.bin: 20 MB a channel, so no two songs share a bank: 10 banks, 4 names
    monkeypatch.setattr(SB, "moved_table_room", lambda head: 4)
    with pytest.raises(E.SoundRoomError) as got:
        _plan(monkeypatch, tmp_path, 160 * MB, room=2)
    assert "image.bin can name only 4 more" in str(got.value)


def test_the_banks_fit_the_free_category_ids_too(monkeypatch, tmp_path):
    # room in the list for 30, but only 5 ids (1-5) the card does not use: the banks grow to fit
    # those, rather than the build dying "no category id is free for a new sound bank" after the plan
    monkeypatch.setattr(SB, "MAX_CATEGORY", 5)
    plan, _logged = _plan(monkeypatch, tmp_path, 400 * MB, room=30)
    banks = plan[0].banks
    assert len(banks) <= 5
    assert sorted(e.idx for _c, g in banks for e in g) == list(range(1, 11))
    assert sorted(c for c, _g in banks) == sorted({c for c, _g in banks})


def test_refusal_names_the_free_ids_when_they_run_out_first(monkeypatch, tmp_path):
    # PR #83 review: the header could name 30, but only 4 ids are free and no two songs share a
    # bank at 160 MB: the refusal names the ids, not "image.bin can name only 4 more"
    monkeypatch.setattr(SB, "MAX_CATEGORY", 4)
    monkeypatch.setattr(SB, "moved_table_room", lambda head: 30)
    with pytest.raises(E.SoundRoomError) as got:
        _plan(monkeypatch, tmp_path, 160 * MB, room=30)
    msg = str(got.value)
    assert "the card has only 4 bank ids free" in msg
    assert "image.bin can name only" not in msg
