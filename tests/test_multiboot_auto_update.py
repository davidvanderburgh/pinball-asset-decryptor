"""Simon (2026-12-17): "Yes, extend it" - a multi-boot card gets the same change a Write makes, so no game on it
restarts the machine every 11 minutes asking Stern's updater to install a downloaded update.

The multi-boot builder turns the automatic install off with the validator bypass, in every game on the card
(Stern's own images too), and writes the update guard's list of those programs on the card's rootfs so INSTALL
pressed twice works there as it does on a single card.
"""
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))

import mkmulticard as mk  # noqa: E402
from pinball_decryptor.plugins.stern import auto_update, valpatch  # noqa: E402
from pinball_decryptor.webui import multiboot_core  # noqa: E402

GAME = os.environ.get("PAD_GODZILLA_116_GAME")
need_game = pytest.mark.skipif(not (GAME and os.path.isfile(GAME)),
                               reason="set PAD_GODZILLA_116_GAME to Stern's Godzilla 1.16 game program")


def _game():
    with open(GAME, "rb") as f:
        return f.read()


def _validator_only(elf):
    """The program with the validator bypassed and nothing else - a card an earlier version built."""
    elf = bytearray(elf)
    over, _st = valpatch.bypass_overlay(bytes(elf))
    for off, b in over.items():
        elf[off:off + len(b)] = b
    site = auto_update.site(bytes(elf))
    if site and site["state"] == "off":                  # the program came with it off: open it again
        elf[site["off"]:site["off"] + 4] = (0xe3500000 | auto_update.AUTO_INSTALL).to_bytes(4, "little")
    return bytes(elf)


@need_game
def test_a_program_bypassed_by_an_earlier_version_reads_auto_until_the_bypass_runs_again():
    elf = _validator_only(_game())
    assert mk.bypass_state(elf) == "auto"
    assert mk.bypass_state(elf, auto=False) == "bypassed"
    state, new_elf, _sidx, notes = mk.bypass_tree_bytes(elf, None, "godzilla_le/game", "godzilla_le")
    assert state == "auto" and new_elf is not None
    assert auto_update.site(new_elf)["state"] == "off"
    assert mk.bypass_state(new_elf) == "bypassed"
    assert any("automatic update install off" in n for n in notes)


@need_game
def test_the_bypass_on_a_stock_program_turns_off_both():
    elf = _game()
    if mk.bypass_state(elf) != "armed":
        pytest.skip("PAD_GODZILLA_116_GAME is not Stern's own program (its validator is bypassed)")
    eoff = valpatch.find_validation_exec(elf)
    state, new_elf, _sidx, _notes = mk.bypass_tree_bytes(elf, None, "godzilla_le/game", "godzilla_le")
    assert state == "armed"
    assert new_elf[eoff:eoff + 4] == valpatch._BX_LR
    assert auto_update.site(new_elf)["state"] == "off"


@need_game
def test_verify_of_an_old_unrecorded_card_still_judges_the_validator_alone():
    elf = _validator_only(_game())
    state, new_elf, _sidx, _n = mk.bypass_tree_bytes(elf, None, "godzilla_le/game", "godzilla_le", auto=False)
    assert state == "bypassed" and new_elf is None


def test_a_program_without_the_check_is_left_alone():
    assert mk.auto_update_overlay(b"\x7fELF" + b"\0" * 200) == {}


def test_the_app_runs_the_bypass_for_an_auto_tree():
    ticked, armed = multiboot_core.bypass_state({"images": [{"bypass": "bypassed"}, {"bypass": "auto"}]})
    assert armed and not ticked


def test_the_state_has_its_own_words():
    assert "automatic update install" in mk.bypass_words("auto")


@pytest.mark.skipif(not (shutil.which("mke2fs") and shutil.which("debugfs")), reason="needs e2fsprogs")
def test_the_programs_list_is_written_read_back_and_taken_away(tmp_path):
    img = str(tmp_path / "p2.img")
    with open(img, "wb") as f:
        f.truncate(4 << 20)
    subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", img], check=True)
    subprocess.run(["debugfs", "-w", "-R", "mkdir /etc", img], check=True, capture_output=True)
    text = "/games/godzilla_le/game 7974912 5215944 ff0050e3\n"
    mk.write_guard_programs(img, str(tmp_path), text)
    assert mk.debugfs_cat(img, mk.GUARD_PROGRAMS) == text.encode()
    assert mk.debugfs_stat(img, mk.GUARD_PROGRAMS)["mode"] & 0o777 == 0o644
    mk.write_guard_programs(img, str(tmp_path), "")
    assert not mk.debugfs_exists(img, mk.GUARD_PROGRAMS)
