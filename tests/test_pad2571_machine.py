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


def test_the_other_games_chips_do_not_count(full, tmp_path):
    with pytest.raises(chips.ChipError, match="U100, U101"):
        machine.lay_out(full(["u100", "u101"], "swe1_"), str(tmp_path / "o"))
