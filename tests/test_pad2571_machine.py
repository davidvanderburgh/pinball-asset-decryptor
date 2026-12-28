"""PAD-2571: a whole Pinball 2000 machine's chips, laid out for an emulator."""

import zipfile

import pytest

from pinball_decryptor.plugins.pinball2000 import chips, machine
from tests.test_pad2571_pinball2000 import (  # noqa: F401 - fixtures
    made, one_process)


@pytest.fixture
def full(tmp_path, made, monkeypatch):  # noqa: F811
    monkeypatch.setattr(machine, "GAME_CHIP", 64)
    path = tmp_path / "in.zip"

    def write(names, prefix="rfm_"):
        with zipfile.ZipFile(path, "w") as z:
            for kind, data in made.items():
                z.writestr("snd_%s.bin" % kind, bytes(data))
            for n in names:
                z.writestr("%s%s.rom" % (prefix, n), n.encode() * 16)
        return str(path)
    return write


def test_names_give_the_chip_number():
    assert machine._number("rfm_u100.rom") == "u100"
    assert machine._number("roms/swe1/U107.bin") == "u107"
    assert machine._number("rfm_u109.rom") == ""
    assert machine._number("rfm_u1000.rom") == ""
    assert machine._named_for("roms/swe1/u100.rom") == "swe1"


def test_the_chips_land_under_the_emulators_names(full, tmp_path):
    game = machine.lay_out(full(["u100", "u101", "u102"]), str(tmp_path / "o"))
    got = {p.name: p.read_bytes() for p in (tmp_path / "o" / game).iterdir()}
    assert set(got) == {"u100.rom", "u101.rom", "u102.rom", "u109.rom",
                        "u110.rom", "28f800.rom"}
    assert got["u101.rom"] == b"u101" * 16
    assert chips.identify("x", got["u109.rom"]).low_first


def test_a_missing_game_chip_is_named(full, tmp_path):
    with pytest.raises(chips.ChipError, match="One is missing here: U101"):
        machine.lay_out(full(["u100"]), str(tmp_path / "o"))
    assert not (tmp_path / "o").exists()


@pytest.fixture
def cut(tmp_path):
    """A zip of files of the given sizes, in MB."""
    def write(**sizes):
        path = tmp_path / "cut.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, size in sizes.items():
                z.writestr("sw1_%s.322" % n, bytes(int(size * 0x100000)))
        return str(path)
    return write


def test_half_dumps_are_named(cut):
    path = cut(**{"u10%d" % i: 4 for i in range(8)})
    said = machine.cut_text(path)
    assert said.startswith("U100-U107 are cut in half here: 4 MB each "
                           "instead of 8 MB.") and "64 Mbit" in said
    assert not machine.whole(path)
    # one that is optional to the game counts too
    path = cut(u100=8, u101=8, u103=4)
    assert machine.cut_text(path).startswith("U103 is cut in half here: 4 MB "
                                             "instead of 8 MB. Read it again")
    assert not machine.whole(path)
    assert machine.cut_text(cut(u100=4, u101=2)).startswith(
        "U100, U101 are the wrong size here (U100: 4 MB, U101: 2 MB).")


def test_good_chips_the_sound_flash_and_other_files_are_not_cut(cut, tmp_path):
    good = cut(u100=8, u101=8)
    assert machine.whole(good) and machine.cut_text(good) == ""
    with zipfile.ZipFile(good, "a") as z:
        z.writestr("sound u100.rom", bytes(0x100000))   # the sound board's own
        z.writestr("u102 label.jpg", bytes(0x91234))
    assert machine.whole(good) and machine.cut_text(good) == ""
    assert machine.cut_text(str(tmp_path / "gone.zip")) == ""


def test_half_dumps_are_not_laid_out(full, tmp_path):
    path = full(["u100", "u101"])
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("rfm_u104.rom", b"x" * 32)
    with pytest.raises(chips.ChipError, match="U104 is cut in half"):
        machine.lay_out(path, str(tmp_path / "o"))


def test_a_game_update_is_laid_out_beside_the_chips(full, tmp_path):
    path = full(["u100", "u101"])
    with zipfile.ZipFile(path, "a") as z:
        for part in chips.UPDATE_PARTS + ("pubboot",):
            for number, version in (("50070", "0150"), ("50070", "0160"),
                                    ("50069", "0210")):
                z.writestr("pin2000_%s_%s_%s.rom" % (number, version, part),
                           version + part)
    game = tmp_path / "o" / machine.lay_out(path, str(tmp_path / "o"))
    assert (game / "update.txt").read_text() == "0160"
    got = {p.name: p.read_text() for p in (game / "update" / "50070").iterdir()}
    assert got == {"pin2000_50070_0160_%s.rom" % p: "0160" + p
                   for p in chips.UPDATE_PARTS}


def test_the_other_games_chips_do_not_count(full, tmp_path):
    with pytest.raises(chips.ChipError, match="U100, U101"):
        machine.lay_out(full(["u100", "u101"], "swe1_"), str(tmp_path / "o"))
