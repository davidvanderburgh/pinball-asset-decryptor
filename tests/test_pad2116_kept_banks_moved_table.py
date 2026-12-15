"""PAD-2116: a build whose sound banks outnumber image.bin's header keeps the
banks of the build before.

The planner keeps each bank's members from one build to the next (PAD-1765), so
the banks a change does not touch are the files the last build encoded and their
records come out of the encode caches.  It gave that up when the kept banks came
to more than a fresh packing, unless they still fitted the names in image.bin's
header beside its fragment table.  On DoomWalrus666's Godzilla Heisei card (316
sounds, 89 banks, the header names 35) the table moves to image.bin's end on
every build (PAD-1715) to name up to 99, but the check still counted 35: five
mode songs swapped for longer ones made the kept banks one or two more than
packed afresh, the whole layout was packed again, 73 of 92 banks changed their
members, and every sound in them was encoded again (11 minutes a bank, the ETA
past 90 minutes where the build took 8).

Fast, no card and no firmware (the PAD-606 planner fixtures).
"""
from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec

MB = 1_000_000

#: 40 sounds of 0.6 to 2.55 MB, packed several to a 5 MB bank
SOUNDS = {i: 600_000 + (i * 7919 % 40) * 50_000 for i in range(1, 41)}


def _plan(monkeypatch, tmp_path, sizes, keep, room, moved):
    """One build's banks for *sizes* (``{idx: bytes}``) with *room* bank names in
    image.bin's header (*moved* with its fragment table moved); *keep* is the
    project folder the sound plan is kept in.  ``(banks as sets of idx, log)``."""
    img = _image(tmp_path)
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i % 256]) * 8}
              for i in sizes]
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    audio_edits = {i: "C:/proj/audio/idx%04d - SOUND %d.wav" % (i, i) for i in grows}
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(SB, "BANK_SLICE", 5 * MB)
    monkeypatch.setattr(SB, "MAPPED_MAX", 41 * MB)   # banks cannot grow past 5 MB
    real = SB.category_slots
    monkeypatch.setattr(SB, "category_slots", lambda head: real(head)[:2] + (room,))
    monkeypatch.setattr(SB, "moved_table_room", lambda head: moved)
    n = max(sizes) + 2
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(n)), n,
                                                    0x9000, 0))
    logged = []
    E._sound_plan_begin(keep)
    try:
        plan = E._plan_sound_banks(
            "game", str(img), params, audio_edits, grows, dict(grows), [], _Reader(), None,
            None, lambda t, *a: logged.append(t), game_sids={i: 500 + i for i in grows})
        E._sound_plan_save()
    finally:
        E._sound_plan_end()
    return [frozenset(e.idx for e in g) for _c, g in plan[0].banks], logged


#: two of the sounds swapped for longer ones (still a bank's worth)
LONGER = {**SOUNDS, 1: 4_200_000, 10: 4_400_000}


def test_longer_sounds_change_few_banks_when_the_table_moves(monkeypatch, tmp_path):
    proj = str(tmp_path / "proj")
    first, _ = _plan(monkeypatch, tmp_path, SOUNDS, proj, room=3, moved=50)
    assert len(first) > 3                      # past the header: the table moves
    fresh, _ = _plan(monkeypatch, tmp_path, LONGER, None, room=3, moved=50)
    again, logged = _plan(monkeypatch, tmp_path, LONGER, proj, room=3, moved=50)
    assert [t for t in logged if "the table moves to image.bin's end" in t]
    # (the case of the ticket: kept, the banks are more than packed afresh)
    assert len(again) > len(fresh)
    same = set(first) & set(again)
    # every bank but the two that held the longer sounds and the ones they went to
    assert len(same) >= len(first) - 4, (len(same), len(first))
    assert sum(1 for b in first if b in set(fresh)) < len(same)
    # every sound once
    assert sorted(i for b in again for i in b) == sorted(LONGER)


def test_kept_banks_never_move_a_table_that_needed_no_moving(monkeypatch, tmp_path):
    """A build whose banks packed afresh the header names beside the table never has the
    table moved to keep the banks of the build before: fresh packing it is."""
    proj = str(tmp_path / "proj")
    _plan(monkeypatch, tmp_path, SOUNDS, proj, room=60, moved=99)
    fresh, _ = _plan(monkeypatch, tmp_path, LONGER, None, room=60, moved=99)
    again, logged = _plan(monkeypatch, tmp_path, LONGER, proj, room=len(fresh), moved=99)
    assert sorted(map(sorted, again)) == sorted(map(sorted, fresh))
    assert not [t for t in logged if "the table moves to image.bin's end" in t]
