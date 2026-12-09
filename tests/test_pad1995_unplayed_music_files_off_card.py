"""PAD-1995: a music mode's file whose every sound id is one the game never plays is taken off the
card, not held in image.bin for good.

DoomWalrus666's Godzilla card was refused for the machine's memory once he added an audio profile:
"Idx0381.wav's file for mode 6 (Stoner Rock) is too long for this card ... at most 37 MB here (this
one needs 80 MB)". His files for idx 95 and idx 199 (sound ids 2548, 2570, which no request of the
game's names) stayed in image.bin in three music modes, and the profile's copies doubled them: 261 MB
held there for good, played by nothing, and image.bin went from 1,753 MB to 1,884 MB.

Fast, no card (the PAD-608 survey fixture).
"""
import struct

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import mode_write as MW
from tests.test_pad606_game_sounds_in_banks import _head, _site
from tests.test_pad608_music_files_in_banks import MASK, _lists
from tests.test_stern_sound_requests import make_elf


def _survey(monkeypatch, tmp_path, unplayed):
    elf, _reg = make_elf(_lists())
    (tmp_path / "game").write_bytes(elf)
    (tmp_path / "image.bin").write_bytes(_head())
    key = {i: struct.pack("<II", 0x1000 + i, i) for i in range(12)}
    params = [{"idx": i, "findkey": key[i], "length": 44100} for i in range(12)]
    sites = [_site(21, key[2]),                        # sid 21: idx 2, a request names it
             _site(23, key[5])]                        # sid 23: idx 5, in no request
    monkeypatch.setattr(E, "_desc_key_mask", lambda *a, **k: MASK)
    monkeypatch.setattr(MW, "request_sids", lambda *a: [])
    monkeypatch.setattr(E, "_wide_descriptors_once",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("none")))
    # idx 5's file in mode 6 and in the audio profile's mode 6 (a combined mode, 14), idx 2's in mode 6
    used = [{"rel": "idx0005.wav", "slot": 5, "mode": 6, "host": 40},
            {"rel": "idx0005.wav", "slot": 5, "mode": 14, "host": 41},
            {"rel": "idx0002.wav", "slot": 2, "mode": 6, "host": 42}]
    lines = []
    got = E._sound_modes_for_banks(
        str(tmp_path / "game"), str(tmp_path / "image.bin"), params, sites, used, [], {},
        lambda m, *a: lines.append(m), unplayed=unplayed)
    return used, got, "\n".join(lines)


def test_a_file_no_request_can_start_is_named_to_come_off_the_card(monkeypatch, tmp_path):
    idle = set()
    _used, (frags, _sids, _seqs), text = _survey(monkeypatch, tmp_path, idle)
    assert idle == {40, 41}                     # both copies, the profile's too
    assert sorted(frags) == [42]                # the played one still goes into a bank
    assert text.count("is not put on this card: the game never plays it") == 2
    assert "stays in image.bin" not in text


def test_without_the_set_the_survey_is_as_it_was(monkeypatch, tmp_path):
    _used, (frags, _sids, _seqs), text = _survey(monkeypatch, tmp_path, None)
    assert sorted(frags) == [42]
    assert text.count("stays in image.bin rather than a sound bank: the game never plays it") == 2


def test_taking_them_off_leaves_no_record_holding_the_file(monkeypatch, tmp_path):
    idle = set()
    used, _got, _text = _survey(monkeypatch, tmp_path, idle)
    grows = {40: (100, 5_000_000), 41: (100, 5_000_000), 42: (100, 9_000_000)}
    edits = {40: "a.wav", 41: "a.wav", 42: "b.wav"}
    sm_grows = dict(grows)
    left = E._sm_take_off(used, [u for u in used if int(u["host"]) in idle], grows, edits, sm_grows)
    assert [u["host"] for u in left] == [42]
    assert list(grows) == list(edits) == list(sm_grows) == [42]


def test_a_host_another_entry_still_plays_stays():
    used = [{"host": 40, "mode": 3}, {"host": 40, "mode": 5}]
    grows = {40: (1, 2)}
    left = E._sm_take_off(used, used[:1], grows)
    assert left == used[1:] and grows == {40: (1, 2)}
