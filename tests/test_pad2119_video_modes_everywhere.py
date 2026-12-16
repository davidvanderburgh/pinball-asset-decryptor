"""PAD-2119: the Video Modes tab shows on every machine the engine already makes video modes for (BoF, DP, AP,
Pinball Brothers, CGC, Stern Spike 1), and a Spike 1 Write grows the project's video mode into the card's game."""
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V
from pinball_decryptor.webui.window import WebWindow as Window


@pytest.fixture(scope="module", autouse=True)
def _plugins():
    registry.load_plugins()


def _mfr(key, era=None):
    m = registry.get_manufacturer(key)
    assert m is not None, key
    if era is not None:
        m.set_era(era)
    return m


def _shown(mfr):
    return Window.video_modes_on(SimpleNamespace(VIDEO_MODE_FLAGS=Window.VIDEO_MODE_FLAGS, current_mfr=None), mfr)


@pytest.mark.parametrize("key", ["bof", "dp", "ap", "cgc", "pb", "jjp", "spooky"])
def test_tab_shows_on_every_maker_the_engine_delivers_to(key):
    assert _shown(_mfr(key))


@pytest.mark.parametrize("era,shown", [("spike2", True), ("spike3", True), ("spike1", True),
                                       ("sam", False), ("whitestar", False)])
def test_stern_eras(era, shown):
    stern = _mfr("stern", era)
    try:
        assert _shown(stern) is shown
    finally:
        stern.set_era("spike2")


def test_no_maker_no_tab():
    assert _shown(None) is False


def test_the_flag_never_turns_on_a_mode_maker():
    # the plain video_modes flag is for makers whose modes are not edited in PAD: never the Modes tab's own flags
    for key in ("bof", "dp", "ap", "cgc"):
        caps = _mfr(key).capabilities
        assert caps.video_modes and not caps.modes


def _mode(root, slug):
    d = os.path.join(root, S1V.MODES_DIR, slug)
    os.makedirs(d)
    with open(os.path.join(d, "video_mode.json"), "w") as f:
        f.write("{}")


def test_project_mode_is_the_first_by_name(tmp_path):
    assert S1V.project_mode(str(tmp_path)) is None
    os.makedirs(tmp_path / S1V.MODES_DIR / "aaa_no_doc")          # a folder with no video mode in it is not one
    _mode(str(tmp_path), "zebra")
    _mode(str(tmp_path), "harbour")
    assert S1V.project_mode(str(tmp_path))[0] == "harbour"


def test_title_for_reads_the_card_name():
    titles = S1V.titles()
    assert "GOT_LE" in titles
    assert S1V.title_for("GOT_LE-1_37.iso", "") == "GOT_LE"
    assert S1V.title_for("got_le-1_37.img", "") == "GOT_LE"
    assert S1V.title_for("card.iso", "GOT_LE") == "GOT_LE"
    assert S1V.title_for("transformers_pin-1.0.18.iso", "transformers_pin") == ""


def test_no_mode_no_plan(tmp_path):
    assert S1V.plan(str(tmp_path / "missing.iso"), str(tmp_path)) is None


def test_toolchain_override(monkeypatch):
    monkeypatch.setenv("PAD_S1_CC", "gcc")
    assert S1V.toolchain() == "gcc"


def _tab(key, era=None):
    from pinball_decryptor.webui.tabs.vmodes import VideoModesTab
    tab = VideoModesTab.__new__(VideoModesTab)
    tab._place = None
    tab.window = SimpleNamespace(current_mfr=_mfr(key, era))
    got = {}
    tab.set = lambda **kw: got.update(kw)
    return tab, got


@pytest.mark.parametrize("key,era,note,recorded", [
    ("cgc", None, True, False), ("stern", "spike1", True, False), ("bof", None, False, False),
    ("pb", None, False, False), ("stern", "spike2", False, True)])
def test_pack_card_words(key, era, note, recorded):
    tab, got = _tab(key, era)
    try:
        tab._publish_machines()
    finally:
        if era:
            _mfr("stern", "spike2")
    assert got["recorded"] is recorded
    assert any(m["note"] for m in got["machines"]) is note
    if note:
        assert "Write builds the video mode into the card" in next(m["note"] for m in got["machines"] if m["note"])
