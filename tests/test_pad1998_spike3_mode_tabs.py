"""PAD-1998: a Spike 3 card keeps the Modes tab and the tabs that ride the mode runtime.

The Spike 3 era's capabilities had no ``modes``, so picking a Spike 3 card hid Modes, Attract,
Video Modes, Play Options, Service Menu and Expression Lights, though each reads a Spike 3 card
and the Spike 3 Write puts their work on it.
"""
import sys
import types

import pytest

from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
from pinball_decryptor.webui.window import WebWindow

MODE_TABS = ("Modes", "Attract", "Video Modes", "Play Options", "Service Menu",
             "Expression Lights")


def _gates(era):
    m = SternManufacturer()
    m.set_era(era)
    win = types.SimpleNamespace()
    win.current_mfr = m
    win.modes_preview_on = lambda mfr=None: WebWindow.modes_preview_on(win, mfr)
    win.vpx_preview_on = lambda: WebWindow.vpx_preview_on()
    return WebWindow._gate(win, m)


@pytest.mark.parametrize("era", ["spike2", "spike3"])
def test_mode_tabs_show_on_spike2_and_spike3(era):
    gates = _gates(era)
    for tab in MODE_TABS:
        assert gates[tab], (era, tab)
    assert gates["Network"]


def test_spike3_keeps_its_own_tabs():
    gates = _gates("spike3")
    for tab in ("Extract", "Write", "Emulate", "Multi-boot", "Test Card", "Mod Pack",
                "Partition Explorer"):
        assert gates[tab], tab
    # its Visual Pinball bridge is PAD-1560's (Windows only, as on Spike 2)
    assert gates["Visual Pinball"] == (sys.platform == "win32")


@pytest.mark.parametrize("era", ["sam", "spike1", "whitestar"])
def test_older_eras_still_have_no_mode_tabs(era):
    gates = _gates(era)
    for tab in MODE_TABS:
        assert not gates[tab], (era, tab)


def test_video_tab_does_not_read_mode_clips_off_a_spike3_card(monkeypatch):
    """The Video tab's which-mode-plays-this-clip reader is Spike 2's: a Spike 3 card is not read."""
    from pinball_decryptor.webui import video_modes
    m = SternManufacturer()
    m.set_era("spike3")
    read = []
    tab = types.SimpleNamespace(mfr=m, _mfr_key=lambda: "stern",
                                _m_reset=lambda: read.append("reset"),
                                _m_card=lambda project: read.append("card") or "")
    video_modes.ModesMixin._m_kick(tab, "C:/proj")
    assert read == ["reset"]


def test_spike3_flashes_an_image_with_no_spike2_options():
    """Build / flash writes a Spike 3 image to a card; the Spike 2 card's keep-data,
    menu-only and network options are not offered on it."""
    m = SternManufacturer()
    m.set_era("spike3")
    assert m.capabilities.flash_image
    assert not m.flash_keep_data and not m.flash_keep_network and m.menu_flash_phases == ()
    m.set_era("spike2")
    assert m.capabilities.flash_image
    assert m.flash_keep_data and m.flash_keep_network and m.menu_flash_phases


def test_the_video_report_opens_a_spike3_card_through_its_games_volume(monkeypatch):
    """PAD-1998: the quality report and source search read a Spike 3 card's
    clips off its unlocked games volume, not Spike 2's partition finder."""
    from pinball_decryptor.plugins.stern import engine, ext4, spike3_card
    from pinball_decryptor.plugins.stern.manufacturer import _SPIKE3_CAPS
    assert _SPIKE3_CAPS.video_quality_report and _SPIKE3_CAPS.video_source_search

    class Vol:
        size, closed = 4096, False

        def close(self):
            Vol.closed = True
    monkeypatch.setattr(engine, "_spike3_card", lambda p: True)
    monkeypatch.setattr(spike3_card, "open_games", lambda p: Vol())
    monkeypatch.setattr(ext4, "Ext4Reader", lambda v, off, size: ("ext4", v, off, size))
    monkeypatch.setattr(engine, "_locate", lambda *a: pytest.fail("Spike 2 finder used"))
    seen = []
    monkeypatch.setattr(engine, "scan_video_quality",
                        lambda reader, *a: seen.append(reader) or ["row"])
    assert engine.card_video_quality("card.raw") == ["row"]
    assert seen[0][0] == "ext4" and seen[0][3] == 4096 and Vol.closed


def test_compare_reads_a_spike3_cards_settings_table():
    """PAD-1998: Compare's Adjustments section reads a Spike 3 (64-bit) game
    program; it said "table not readable" before (library card, else skip)."""
    from tests.test_pad1321_spike3_menu_rows import program
    from pinball_decryptor.plugins.stern import compare
    _g, _v, elf = program("fallout_le")
    adjust, _scores = compare._firmware_tables(elf)
    assert adjust and len(adjust) > 100 and "AD_CUSTOM_MESSAGE" in adjust
    # The high-score board reads off the same 64-bit program (PAD-1998).
    assert _scores, "high-score board not readable"
    gc = next(r for r in _scores.values() if r["display"] == "GRAND CHAMPION")
    assert (gc["initials"], gc["player"]) == ("FLN", "FLYNN")


@pytest.mark.parametrize("key", [
    "fallout_le", "pokemon_le", "star_wars_2025_le", "star_wars_2025_pro",
    "star_wars_elg", "transformers_mtmte_le", "walking_dead_remastered_le"])
def test_spike3_high_score_board_starts_at_grand_champion(key):
    """PAD-1998: the high-score reader walks 8-byte records on Spike 3, and
    never takes a run of settings records for the board (SW 2025 Pro 0.84
    did before initials had to be plain text)."""
    from tests.test_pad1321_spike3_menu_rows import program
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    from pinball_decryptor.plugins.stern.high_scores import HighScoreDefaults
    _g, _v, elf = program(key)
    rows = HighScoreDefaults(elf, AdjustmentTable(elf, wide_ok=True)).rows
    assert rows[0]["display"] == "GRAND CHAMPION"
    assert rows[0]["adjustment"] == "AD_GRAND_CHAMPION_SCORE"
    assert all(r["initials"].isascii() for r in rows)


def test_card_readers_take_the_titles_program_not_the_spike3_menu():
    """PAD-1998: Compare and Info read the game program; on Spike 3 the
    "game" beside image.bin is the 4 MB spike_menu, not the title's."""
    from pinball_decryptor.plugins.stern.info import _game_elf_bytes

    class R:
        def peek(self, node, n):
            return b"\x7fELF"

        def read_file_bytes(self, node):
            return node["name"].encode()

    def found(img, elves):
        return {"image_bin_path": img, "game_elves": {
            k: {"size": 10, "name": k} for k in elves}}
    s3 = found("/fallout_le/spike3/spike_menu/image.bin",
               ["/fallout_le/game", "/fallout_le/spike3/spike_menu/game"])
    assert _game_elf_bytes(R(), s3) == b"/fallout_le/game"
    s2 = found("/godzilla_le/image.bin", ["/godzilla_le/game"])
    assert _game_elf_bytes(R(), s2) == b"/godzilla_le/game"
