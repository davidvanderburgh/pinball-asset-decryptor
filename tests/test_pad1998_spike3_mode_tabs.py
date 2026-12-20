"""PAD-1998: a Spike 3 card keeps the Modes tab and the tabs that ride the mode runtime.

The Spike 3 era's capabilities had no ``modes``, so picking a Spike 3 card hid Modes, Attract,
Video Modes, Play Options, Service Menu and Expression Lights, though each reads a Spike 3 card
and the Spike 3 Write puts their work on it.
"""
import os
import sys
import types

import pytest

from tests import stern_cards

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
    win.VIDEO_MODE_FLAGS = WebWindow.VIDEO_MODE_FLAGS
    win.video_modes_on = lambda mfr=None: WebWindow.video_modes_on(win, mfr)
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
        # PAD-2119: a Spike 1 Write builds the project's video mode into the card, so its tab
        # shows; PAD-2162: Spike 1 has custom modes too, so its Modes tab shows
        assert gates[tab] == (era == "spike1" and tab in ("Modes", "Video Modes")), (era, tab)


def test_video_tab_reads_mode_clips_off_a_spike3_card(monkeypatch):
    """PAD-2000: the Video tab's which-mode-plays-this-clip reader reads a Spike 3 card's
    64-bit program too (it was Spike 2's only)."""
    from pinball_decryptor.webui import video_modes
    m = SternManufacturer()
    m.set_era("spike3")
    read = []

    class Stop(Exception):
        pass

    def card(project):
        read.append("card")
        raise Stop
    tab = types.SimpleNamespace(mfr=m, _mfr_key=lambda: "stern",
                                _m_reset=lambda: read.append("reset"), _m_card=card)
    with pytest.raises(Stop):
        video_modes.ModesMixin._m_kick(tab, "C:/proj")
    assert read == ["card"]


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


def test_spike3_has_the_default_settings_tab():
    assert _gates("spike3")["Default Settings"]


def test_spike3_settings_patch_round_trips_on_the_program():
    """PAD-1998: defaults, a range and a Grand Champion go into a Spike 3
    program at its own size and read back (library card, else skip)."""
    from tests.test_pad1321_spike3_menu_rows import program
    from pinball_decryptor.plugins.stern import spike3_settings as S
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    from pinball_decryptor.plugins.stern.high_scores import HighScoreDefaults
    _g, _v, raw = program("fallout_le")
    new, n_set, n_names = S.patch_program(
        raw, {"AD_FREE_PLAY": 1, "AD_BALLS_PER_GAME": 5}, {},
        {"GRAND CHAMPION": {"initials": "PAD", "name": "PADTEST"}})
    assert len(new) == len(raw) and (n_set, n_names) == (2, 1)
    t = AdjustmentTable(new, wide_ok=True)
    assert t.get("AD_FREE_PLAY")["default"] == 1
    assert t.get("AD_BALLS_PER_GAME")["default"] == 5
    gc = HighScoreDefaults(new, t).by_label()["GRAND CHAMPION"]
    assert (gc["initials"], gc["name"]) == ("PAD", "PADTEST")
    runs = S.changed_runs(raw, new)
    assert runs and sum(n for _o, n in runs) < 64


def test_changed_runs():
    from pinball_decryptor.plugins.stern.spike3_settings import changed_runs
    assert changed_runs(b"abcdef", b"aXcdYZ") == [(1, 1), (4, 2)]
    assert changed_runs(b"abc", b"abc") == []


def test_defaults_tab_reads_a_spike3_card():
    """PAD-1998: the Defaults tab lists a Spike 3 card's settings and board,
    with the Spike 2-only patches left off (library card, else skip)."""
    from tests.test_pad1321_spike3_menu_rows import CARDS, LIBRARY, program
    from pinball_decryptor.webui.tabs.defaults import read_image
    program("fallout_le")                       # skips with no card / key
    res = read_image(stern_cards.in_library(LIBRARY, CARDS["fallout_le"]))
    assert res[0] == "ok", res
    _ok, table, part, fw, rows, _p, hstd, every, plan, coin, wizard, top = res
    assert fw == "/fallout_le/game" and len(every) > 400 and rows
    assert hstd.rows[0]["display"] == "GRAND CHAMPION"
    assert (plan, coin, wizard, top) == (None, None, None, None)


def test_a_spike3_build_bakes_staged_settings_through_spike3_settings(
        monkeypatch, tmp_path):
    """PAD-1998: after a Spike 3 Write the staged settings and scores go to
    spike3_settings.bake, not Spike 2's CardImage patch."""
    from pinball_decryptor import app as A
    from pinball_decryptor.plugins.stern import spike3, spike3_settings
    out = tmp_path / "card.raw"
    out.write_bytes(b"\0" * 4096)
    seen, logs = [], []
    monkeypatch.setattr(spike3, "is_spike3_card", lambda p: True)
    monkeypatch.setattr(spike3_settings, "bake",
                        lambda card, vals, ranges=None, names=None, log=None, expose=None:
                        seen.append((card, vals, ranges, names)) or 3)
    obj = A.App.__new__(A.App)
    obj._defaults_baked = False
    obj._current_mfr = types.SimpleNamespace(
        capabilities=types.SimpleNamespace(settings_editor=True))
    staged = {"AD_FREE_PLAY": 1}
    names = {"GRAND CHAMPION": {"initials": "PAD", "name": "PADTEST"}}
    obj.window = types.SimpleNamespace(
        write_assets_var=types.SimpleNamespace(get=lambda: str(tmp_path)),
        staged_default_settings=lambda d: staged,
        staged_setting_ranges=lambda d: {},
        staged_high_scores=lambda d: names,
        staged_menu_expose=lambda d: None,
        _target_write_path=lambda: str(out),
        append_log=lambda m, *a: logs.append(m))
    obj._apply_staged_settings_to_build()
    assert seen == [(str(out), staged, {}, names)]
    assert obj._defaults_baked and "Spike 3 card" in logs[-1]


def _as_card_in_reader(monkeypatch, path):
    """Make *path* read as an SD card in the reader (RawDeviceFile reads a
    plain file too); returns the list of paths opened that way."""
    from pinball_decryptor.core import rawdevice
    opened = []
    real = rawdevice.RawDeviceFile

    class Spy(real):
        def __init__(self, p, *a, **k):
            opened.append(p)
            super().__init__(p, *a, **k)
    monkeypatch.setattr(rawdevice, "RawDeviceFile", Spy)
    monkeypatch.setattr(rawdevice, "is_device_path", lambda p: p == path)
    return opened


def test_a_spike3_card_in_the_reader_is_named_and_switches_the_era(monkeypatch):
    """PAD-1998: a Spike 3 card in the reader is found, named off its own
    games volume (no file name to go by) and read through RawDeviceFile
    (library card, else skip)."""
    from tests.test_pad1321_spike3_menu_rows import CARDS, LIBRARY, program
    program("fallout_le")
    card = stern_cards.in_library(LIBRARY, CARDS["fallout_le"])
    opened = _as_card_in_reader(monkeypatch, card)
    m = SternManufacturer()
    assert m.card_era(card) == "spike3"
    assert m.identify_card(card) == "Fallout LE (Spike 3) 0.82.0"
    assert opened and set(opened) == {card}
    m.set_era("spike3")
    pipe = m.make_direct_ssd_extract_pipeline(card, "out", *[None] * 4)
    assert type(pipe).__name__ == "Spike3ExtractPipeline"
    assert m.direct_ssd_extract_phases[0] == "Detect"


def test_spike3_card_line_without_a_key(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_card

    def no_key(*a, **k):
        raise spike3_card.Spike3KeyError("no key")
    monkeypatch.setattr(spike3_card, "open_games", no_key)
    assert spike3_card.identify("card") == "Stern Spike 3 card"


def test_spike3_is_not_written_in_place_on_the_card():
    """PAD-1998: the Write tab offers no in-place SD write on Spike 3 (its
    Write builds an image for Build / flash); Spike 2 keeps it."""
    from pinball_decryptor.webui.tabs.write import _direct_ok
    m = SternManufacturer()
    m.set_era("spike2")
    assert _direct_ok(m)
    m.set_era("spike3")
    assert m.capabilities.direct_ssd and not _direct_ok(m)
    with pytest.raises(ValueError):
        m.make_direct_ssd_write_pipeline("dev", "assets", *[None] * 4)


def test_picking_a_card_of_another_era_switches_the_app(monkeypatch):
    """PAD-1998: the drive pick switches the era like a picked image does,
    and the drive list read again keeps the card the user picked."""
    from pinball_decryptor.webui.tabs.extract import ExtractTab
    m = SternManufacturer()
    m.set_era("spike2")
    applied = []
    tab = types.SimpleNamespace(
        _card_seq=1, mfr=m, get=lambda k: True,
        window=types.SimpleNamespace(
            apply_manufacturer=lambda mfr, reset_era: applied.append(mfr._era),
            cb={}),
        set=lambda **k: None)
    ExtractTab._apply_card_identity(tab, 1, m, "Fallout LE (Spike 3) 0.82.0",
                                    "spike3", r"\\.\PhysicalDrive3")
    assert m._era == "spike3" and applied == ["spike3"]
    assert tab._keep_device == r"\\.\PhysicalDrive3"


def test_the_drive_list_read_again_keeps_the_picked_card(monkeypatch):
    from pinball_decryptor.core import drives as D
    from pinball_decryptor.webui.tabs.extract import ExtractTab
    monkeypatch.setattr(D, "visible_drives", lambda drives, prefer, keep: drives)
    a = types.SimpleNamespace(display="A", device_path="devA")
    b = types.SimpleNamespace(display="B", device_path="devB")
    shown = []
    m = SternManufacturer()
    tab = types.SimpleNamespace(
        _enum_seq=1, mfr=m, _keep_device="devB", set=lambda **k: None,
        log=lambda *a: None,
        extract_drive_display_var=types.SimpleNamespace(set=shown.append),
        _on_drive_selected=lambda: None)
    ExtractTab._apply_drives(tab, 1, m, [a, b], (a, "high", ""))
    assert shown == ["B"] and tab._keep_device == ""
