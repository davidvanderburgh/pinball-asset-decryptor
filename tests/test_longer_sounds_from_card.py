"""A card's longer game sounds in an earlier Write's sound banks come back as replacements.

Simon (DragonRR), 2026-12-11: an extract of a card PAD wrote left PAD's own sound banks alone, so the
project held the game's stock sound wherever the card plays the user's longer one (about 100 sounds
on a Heisei 2.3.3C card). The extract now decodes them, and once the baseline is made each goes over
its sound in audio/ as a replacement, the stock file kept in .orig/.

Fast, no card and no firmware.
"""
import json
import os
import struct

from pinball_decryptor.core import checksums, staged_originals
from pinball_decryptor.plugins.stern import engine as E


def _project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "audio").mkdir(parents=True)
    (proj / "audio" / "idx0100 - ROAR.wav").write_bytes(b"stock roar")
    (proj / "audio" / "idx0200.wav").write_bytes(b"stock 200")
    (proj / "audio" / "idx0300.wav").write_bytes(b"stock 300")
    checksums.generate_checksums(str(proj))
    src = proj.joinpath(*E._PAD_GAME_FILES)
    src.mkdir(parents=True)
    (src / "music_cat12_0002.wav").write_bytes(b"longer roar")
    (src / "music_cat12_0003.wav").write_bytes(b"longer 200")
    (src / E.GAME_BANK_INDEX).write_text(json.dumps({
        "music_cat12_0002.wav": 100, "music_cat12_0003.wav": 200,
        "music_cat13_0002.wav": 300}))                 # (not decoded: left as it is)
    return proj


def test_the_longer_sounds_go_over_their_sounds_as_replacements(tmp_path):
    proj = _project(tmp_path)
    logged = []
    assert E.longer_sounds_from_card(str(proj), lambda t, *a: logged.append(t)) == 2
    assert (proj / "audio" / "idx0100 - ROAR.wav").read_bytes() == b"longer roar"
    assert (proj / "audio" / "idx0200.wav").read_bytes() == b"longer 200"
    assert (proj / "audio" / "idx0300.wav").read_bytes() == b"stock 300"
    # the stock files are kept, and a Write sees the two as changed
    assert staged_originals.has_snapshot(str(proj), "audio/idx0100 - ROAR.wav")
    assert sorted(checksums.all_changed(str(proj))) == ["audio/idx0100 - ROAR.wav",
                                                        "audio/idx0200.wav"]
    assert not proj.joinpath(*E._PAD_GAME_FILES).exists()
    assert [t for t in logged if t.startswith("2 of the game's sounds")]


def test_a_sound_changed_while_the_extract_ran_keeps_the_user_s_file(tmp_path):
    # PAD-2280: the tabs work during an Extract, and this step comes at its end
    proj = _project(tmp_path)
    mine = proj / "audio" / "idx0200.wav"
    staged_originals.snapshot(str(proj), "audio/idx0200.wav",
                              checksums.read_baseline_any(str(proj))["audio/idx0200.wav"])
    mine.write_bytes(b"the user's own")
    assert E.longer_sounds_from_card(str(proj)) == 1
    assert mine.read_bytes() == b"the user's own"
    assert (proj / "audio" / "idx0100 - ROAR.wav").read_bytes() == b"longer roar"


def test_a_project_without_them_is_left_alone(tmp_path):
    proj = tmp_path / "p"
    (proj / "audio").mkdir(parents=True)
    assert E.longer_sounds_from_card(str(proj)) == 0


def test_a_sid_names_its_sound_by_the_stock_key():
    blank = E._DescSite(*([None] * len(E._DescSite._fields)))
    payload = struct.pack("<II", 0x1234, 0x5678)
    s1 = blank._replace(sid=1068, payload=payload)
    s2 = blank._replace(sid=2000, payload=struct.pack("<II", 1, 2))
    mask = E._DESC_KEY2_MASK
    params = [{"idx": 7, "findkey": E._play_key(payload, 1068, mask)},
              {"idx": 8, "findkey": b"\x00" * 8}]
    assert E._sid_sounds(params, [s1, s2], mask) == {1068: {7}}


def test_the_card_s_own_sounds_keep_their_loudness_until_replaced(tmp_path):
    # matched to the stock sound's loudness, a Heisei card's 120 came out about twice as loud and
    # clipped: the ones still the card's own file are encoded against themselves
    proj = _project(tmp_path)
    E.longer_sounds_from_card(str(proj))
    own = json.loads((proj / E.CARD_SOUNDS_FILE).read_text())
    assert sorted(own) == ["audio/idx0100 - ROAR.wav", "audio/idx0200.wav"]
    edits = {100: "audio/idx0100 - ROAR.wav", 200: "audio/idx0200.wav",
             300: "audio/idx0300.wav"}
    got = E._card_own_sounds(str(proj), edits)
    assert sorted(got) == [100, 200]
    # a sound the user replaces after the extract is theirs again
    (proj / "audio" / "idx0200.wav").write_bytes(b"the user's own")
    assert sorted(E._card_own_sounds(str(proj), edits)) == [100]


def test_a_sound_cut_in_the_temp_folder_of_another_drive_is_not_the_card_s_own(tmp_path, monkeypatch):
    # a Write cuts a sound to its room in the temp folder: with the project on H: and that on C: it stopped with
    # "path is on mount 'C:', start on mount 'H:'"
    proj = _project(tmp_path)
    E.longer_sounds_from_card(str(proj))
    real, cut = os.path.relpath, str(tmp_path / "work" / "idx0200.wav")

    def relpath(path, *a):
        if path == cut:
            raise ValueError("path is on mount 'C:', start on mount 'H:'")
        return real(path, *a)
    monkeypatch.setattr(E.os.path, "relpath", relpath)
    assert sorted(E._card_own_sounds(str(proj), {100: "audio/idx0100 - ROAR.wav", 200: cut})) == [100]


def test_on_a_card_grown_before_every_bankable_sound_goes_into_a_bank(monkeypatch, tmp_path):
    """PR #85 review: with image.bin grown by an earlier build, a replacement that stays in
    image.bin is trimmed, so the planner banks every one a bank can hold even when image.bin
    has room (a card with no music modes, whose banked sounds fit image.bin after all)."""
    from pinball_decryptor.plugins.stern import bank_build as BB
    from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
    from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec
    img = _image(tmp_path)
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8} for i in (1, 2)]
    grows = {1: (100, 400), 2: (100, 50)}
    audio_edits = {i: "C:/proj/audio/idx%04d.wav" % i for i in grows}
    monkeypatch.delenv(BB.BANK_CAP_ENV, raising=False)
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(3)), 3,
                                                    0x9000, 0))

    def plan(**kw):
        return E._plan_sound_banks(
            "game", str(img), params, dict(audio_edits), dict(grows), dict(grows), [],
            _Reader(), None, None, lambda *a, **k: None, game_sids={1: 501, 2: 502}, **kw)[0]
    assert plan() is None                               # room in image.bin: it would grow
    banked = plan(bank_all=True)
    assert sorted(banked.grows) == [1, 2]
