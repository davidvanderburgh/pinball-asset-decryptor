"""PAD-2016: Editions and Music Mode on Pokemon LE and Pro 0.88 (Spike 3).

0.88's operator menu is 0.87's (PAD-1505, PAD-1553): the same spare settings, so both go on it once proven in the
emulator, as 0.87's did. See docs/plans/spike3_modes.md, "Pokemon LE and Pro 0.88 (PAD-2016)", for the rig runs.

The program checks run when PAD_S3_PROGRAMS names a folder holding pokemon_le-0.88.game and pokemon_pro-0.88.game (the
cards' /games/<title>/game), as tests/test_pad2016_pokemon_088_ports.py's do.
"""
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import editions as Ed
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import sound_modes as SMo
from pinball_decryptor.plugins.stern import spike3_menu as S3M
from pinball_decryptor.plugins.stern import spike3_music as S3MU

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3")
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
NAMES = ["Standard", "Dark Side"]
GAMES = ("pokemon_le", "pokemon_pro")


def _program(game):
    path = os.path.join(PROGS, "%s-0.88.game" % game) if PROGS else ""
    if not path or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.88.game" % game)
    with open(path, "rb") as f:
        return f.read()


@pytest.mark.parametrize("game", GAMES)
def test_0_88_is_a_proven_music_mode_and_edition_build(game):
    key = "%s-0.88" % game
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal(game, "0.88.0") == ""


@pytest.mark.parametrize("game", GAMES)
def test_0_87_stays_proven_beside_it(game):
    assert "%s-0.87" % game in S3MU.PROVEN and "%s-0.87" % game in Ed.SPIKE3_PROVEN
    assert Ed.spike3_refusal(game, "0.87.0") == ""


def test_the_refusal_names_0_88():
    why = Ed.spike3_refusal("some_new_title", "0.10.0")
    assert "Pokemon 0.87 and 0.88, LE and Pro" in why


@pytest.mark.parametrize("game", GAMES)
def test_its_port_names_the_lookup_the_modes_swap_at(game):
    with open(os.path.join(PORTS, "%s-0.88.port" % game), encoding="utf-8") as f:
        assert any(ln.split()[:2] == ["site", "sound_lookup"] for ln in f if ln.startswith("site "))


@pytest.mark.parametrize("game", GAMES)
def test_the_audio_tab_offers_them_on_0_88(game):
    from pinball_decryptor.plugins.stern import mode_project as MP
    prof = next((p for k, p in MP.profiles().items() if SMo.title_key(p) == "%s-0.88" % game
                 and S3MU.is_spike3(p)), None)
    if prof is None:
        pytest.skip("no %s 0.88 Spike 3 profile" % game)
    assert SMo.title_refusal(prof) == ""
    assert "only the music modes" in SMo.title_refusal(prof, turns=True)   # the rest of the pane stays Spike 2's


@pytest.mark.parametrize("game", GAMES)
def test_edition_grows_onto_attract_mode(game):
    out, settings, refused = S3M.grow(_program(game), [(MS.EDITION, 2, NAMES)])
    assert not refused and [s.key for s in settings] == [MS.EDITION]
    assert settings[0].where == "Adjustments > Machine Settings > Attract Mode"
    assert Ed.in_program(out) == {"values": 2, "help": "1 = Standard, 2 = Dark Side", "id": settings[0].id}


@pytest.mark.parametrize("game", GAMES)
def test_music_mode_grows_onto_audio_content_beside_edition(game):
    modes = SimpleNamespace(count=2, menu_names=lambda: ["Standard", "Custom A", "Custom B"])
    setting, grown = S3MU.menu_program(_program(game), modes, [(MS.EDITION, 2, NAMES)])
    assert setting.key == MS.MUSIC_MODE and not MS.check(grown, setting)
    assert setting.where == "Adjustments > Machine Settings > Audio Content"
    assert Ed.in_program(grown)["values"] == 2
