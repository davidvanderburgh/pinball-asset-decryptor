"""PAD-2204: Editions and Music Mode on The Walking Dead Remastered LE 0.95 (Spike 3).

0.92's menu had no setting to spare, so neither went on it. 0.95's menu has one, and the rig walk
(tools/spike3_emu/proofs/edmusproof.sh, 2026-12-18) set MUSIC MODE to 3, 1 and 2 and EDITION to 2, each read back
from the game's store, with modes 3 and 2 playing their tones and mode 1 the game's own sound.
"""
import os

from pinball_decryptor.plugins.stern import editions as Ed
from pinball_decryptor.plugins.stern import spike3_music as S3MU

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3")
GAME = "walking_dead_remastered_le"


def test_0_95_is_a_proven_music_mode_and_edition_build():
    key = GAME + "-0.95"
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal(GAME, "0.95.0") == ""


def test_0_92_still_has_no_room_for_them():
    key = GAME + "-0.92"
    assert key in S3MU.NO_ROW and key not in S3MU.PROVEN
    assert key in Ed.SPIKE3_FULL and key not in Ed.SPIKE3_PROVEN
    assert Ed.spike3_refusal(GAME, "0.92.0") != ""


def test_the_refusal_names_0_95():
    why = Ed.spike3_refusal("some_new_title", "0.10.0")
    assert "Walking Dead Remastered LE 0.95" in why


def test_its_port_names_the_lookup_the_modes_swap_at():
    with open(os.path.join(PORTS, GAME + "-0.95.port"), encoding="utf-8") as f:
        assert any(ln.split()[:2] == ["site", "sound_lookup"] for ln in f if ln.startswith("site "))
