"""PAD-1744: sound banks packed first fit, biggest first.

A Godzilla card with songs on four music modes was refused with "need 37 sound banks on this
card, and image.bin can name only 35 more" though its ~1.7 GB of banked sound fits 31 banks of
the 55 MB each can be: the banks were filled in order, each closed at the first sound that did
not fit, so a 30 MB song's bank never took the shorter sounds that came after it.

Fast, no card and no firmware (the PAD-606 planner fixtures).
"""
from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec

MB = 1_000_000


def _one(i, n):
    return SB.BankUnit([SB.BankEdit(i, b"\0" * 24, 100, 300, n)])


def test_a_big_song_s_bank_takes_the_short_sounds_after_it():
    units = [_one(i, 29 * MB) for i in (1, 2, 3)] + [_one(i, 10 * MB) for i in (4, 5, 6)]
    banks = SB.split_units(units, limit=40 * MB)
    assert [[u.edits[0].idx for u in b] for b in banks] == [[1, 4], [2, 5], [3, 6]]


def test_every_unit_once_and_no_bank_past_the_limit():
    sizes = [33, 31, 27, 26, 25, 22, 22, 22, 20, 20, 19, 17, 15, 12, 9, 7, 5, 3, 2, 1, 1, 1]
    units = [_one(i, n * MB) for i, n in enumerate(sizes)] + [_one(99, 70 * MB)]
    banks = SB.split_units(units, limit=55 * MB)
    assert sorted(u.edits[0].idx for b in banks for u in b) == sorted(list(range(len(sizes)))
                                                                      + [99])
    assert [b for b in banks if len(b) == 1 and b[0].edits[0].idx == 99]
    assert all(SB.unit_bytes(b) <= 55 * MB for b in banks if len(b) > 1)
    # 340 MB of sounds: 7 banks of 55 MB at the least, and the 70 MB one a bank of its own
    assert len(banks) == 8


def test_the_reporters_case_fits_the_header(monkeypatch, tmp_path):
    """Room for 3 banks and 40 MB a bank (320 MB beside image.bin): filled in order the six
    songs took 4 banks and the Write was refused; first fit pairs each 29 with a 10."""
    img = _image(tmp_path)
    sizes = {1: 29 * MB, 2: 29 * MB, 3: 29 * MB, 4: 10 * MB, 5: 10 * MB, 6: 10 * MB}
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8} for i in sizes]
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    audio_edits = {i: "C:/proj/audio/idx%04d - SONG %d.wav" % (i, i) for i in grows}
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(SB, "BANK_SLICE", 5 * MB)
    monkeypatch.setattr(SB, "MAPPED_MAX", 320 * MB)
    real = SB.category_slots
    monkeypatch.setattr(SB, "category_slots", lambda head: real(head)[:2] + (3,))
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(7)), 7,
                                                    0x9000, 0))
    logged = []
    plan = E._plan_sound_banks(
        "game", str(img), params, audio_edits, grows, dict(grows), [], _Reader(), None, None,
        lambda t, *a: logged.append(t), game_sids={i: 500 + i for i in grows})
    banks = plan[0].banks
    assert len(banks) == 3
    assert sorted(sorted(e.idx for e in g) for _c, g in banks) == [[1, 4], [2, 5], [3, 6]]
    assert len({c for c, _g in banks}) == 3
    assert [t for t in logged if "can name only 3 more" in t]


def test_two_modes_files_sharing_a_part_share_its_copy_in_one_bank(monkeypatch, tmp_path):
    """First fit can put any two groups in one bank (filled in order only neighbours shared
    one): two modes' files of one song in parts, each group with a copy of the same part,
    get one copy of it in the bank and a descriptor for each of their lines."""
    from tests.test_pad791_mode_files_in_parts_in_banks import MASK, _group, _u
    from tests.test_pad779_songs_in_parts_in_banks import _key
    import struct
    img = _image(tmp_path)
    params = [{"idx": i, "chan": 2, "length": 1000 + i, "findkey": _key(i)} for i in range(1, 9)]
    grows = {5: (1000, 400000), 6: (1000, 300000), 4: (1000, 350000), 7: (1000, 250000),
             1: (1000, 200000)}
    audio_edits = {5: "m5.wav", 6: "m6.wav", 4: "n4.wav", 7: "n7.wav", 1: "intro.wav"}
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(9)), 9,
                                                    0x9000, 0))
    g2 = _group()
    us3 = [_u(2, 4, mode=3), _u(3, 7, mode=3)]
    g3 = BB.ModeSeq([4, 7], [(3, 10, 1, us3), (3, 11, 4, us3[:1]), (3, 12, 4, us3)],
                    g2.descs, [1], {1: (1000, 200000)})
    plan, _e, _g = E._plan_sound_banks(
        "game", str(img), params, audio_edits, grows, {1: grows[1]}, [], _Reader(), None, None,
        lambda m, *a: None, sm_seqs=[g2, g3])
    ((cat, group),) = plan.banks
    assert sorted(e.idx for e in group) == [1, 4, 5, 6, 7]
    assert len(plan.sm_seqs[cat]) == 2
    # the bank as the Write stages it, and each line's descriptor
    al = [h for g in plan.sm_seqs[cat] for _n, h in BB.mode_seq_fragments(g)[1]]
    _d, places = SB.plan_bank([SB.BankEdit(e.idx, b"\0" * 24, 44100, e.new_length, 20000)
                               for e in group], aliases=al, desc_slot=0x60)
    params = [{"idx": i, "chan": 2, "length": 44100, "findkey": _key(i)} for i in range(1, 9)]
    rows = [{"idx": pl.new_idx, "host": pl.idx, "length": pl.length,
             "findkey": bytes([0xb0 + pl.idx]) * 8} for pl in SB.records(places)]
    sites = [E._DescSite(10, 0, b"", _key(1), 0, b"", 0)]
    monkeypatch.setattr(E, "_desc_key_mask", lambda *a: MASK)
    warned = []
    given, played = E._bank_mode_seq_descs(params, sites, plan.sm_seqs[cat], places, rows,
                                           False, 0, lambda m, *a: warned.append(m))
    assert warned == []
    by_mode = sorted((u["mode"], s) for u, s, _n in played)
    assert by_mode == [(2, 10), (2, 10), (2, 11), (2, 12), (2, 12),
                       (3, 10), (3, 10), (3, 11), (3, 12), (3, 12)]
    # each mode's sound id 10 opens with the one copy of the part, then that mode's files
    copy = bytes([0xb1]) * 8
    frag = {(u["mode"], s): n for u, s, n in played}
    names = lambda n: [pl for _o, pl in E._op11_payloads(given[n])]
    assert names(frag[2, 10]) == [copy, bytes([0xb5]) * 8, bytes([0xb6]) * 8]
    assert names(frag[3, 10]) == [copy, bytes([0xb4]) * 8, bytes([0xb7]) * 8]
    assert frag[2, 10] != frag[3, 10]
