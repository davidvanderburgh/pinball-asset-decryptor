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
