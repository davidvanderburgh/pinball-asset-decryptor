"""PAD-2256: the Colors bar on the Themes tab only ever changes a theme's video look.  Left on the overlay, the machine
screen or the shared files profile (no theme picked), Black and white meant for the videos went over the pictures too."""
import os

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import scene_variants as SV
from tests.test_webui_images import _project, _set_folder
from tests.webui_harness import web_app

_JS = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static", "js", "tabs")


def _src(name):
    with open(os.path.join(_JS, name), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def bar(tmp_path):
    proj, _reps = _project(tmp_path)
    SV.set_themes_on(proj, True)
    SV.add_set(proj, "Dark")
    SV.add_set(proj, "Red")
    with web_app(tmp_path, mfr="stern") as w:
        _set_folder(w, proj)
        svc = w.window.service("color")
        w.run(svc._load)
        assert svc._project == proj and svc._on_display
        svc.proj, svc.w = proj, w
        yield svc


def _elsewhere(proj):
    """Every profile that reaches a picture: the overlay, the screen and the shared files one."""
    return {k: v for k, v in staged_changes.load(proj).items() if "color" in k and k != "video_color_profiles"}


def _looks(proj):
    return staged_changes.load(proj).get("video_color_profiles") or {}


@pytest.mark.parametrize("left_on", ["display", "screen", "assets"])
def test_a_look_goes_to_the_themes_videos_whatever_the_bar_was_left_on(bar, left_on):
    call = bar.w.call
    call("color.set_mode", left_on)
    before = _elsewhere(bar.proj)
    call("ui.select_tab", "themes")
    call("color.theme_look", 2, "Dark", False)
    bar.w.drain()
    assert bar.w.state("color")["theme_look"] == 2
    call("color.set_file")                       # the tab just left closing late
    call("color.set_mode", "display")            # and a mode sent from it
    assert call("color.preset", "bw") is not False
    assert SV.video_key(2) in _looks(bar.proj)
    assert SV.video_key(3) not in _looks(bar.proj)
    assert _elsewhere(bar.proj) == before
    call("ui.select_tab", "scenes")
    assert bar._theme_bar is None and bar._mode == left_on and bar._file is None


def test_with_no_theme_picked_nothing_is_stored(bar):
    call = bar.w.call
    before = _elsewhere(bar.proj)
    call("ui.select_tab", "themes")
    call("color.theme_look", 0, "", False)
    call("color.preset", "bw")
    call("color.undo")
    assert _elsewhere(bar.proj) == before
    assert not _looks(bar.proj)
    assert bar.w.state("color")["theme_look"] == 0


def test_another_project_drops_the_theme(bar, tmp_path):
    bar.w.call("ui.select_tab", "themes")
    bar.w.call("color.theme_look", 2, "Dark", False)
    other = tmp_path / "other"
    other.mkdir()
    _set_folder(bar.w, str(other))
    bar.w.run(bar.on_project, str(other))
    assert bar._theme_bar == 0 and bar._file is None


def test_the_page_offers_nothing_but_the_video_look():
    themes, pane = _src("themes.js"), _src("color_pane.js")
    assert 'host="themes"' in themes and 'host="video"' not in themes
    assert "s.per_file && !theme ?" in pane              # no Files / Machine screen / Overlay tabs
    assert "s.theme_look === theme.n" in pane            # controls only once the app is on that theme


@pytest.fixture
def other_maker(tmp_path, monkeypatch):
    """The bar on a maker whose machine colors nothing itself, with themes offered there."""
    from pinball_decryptor.webui.tabs.image_sets import ImageSetsService
    proj, _reps = _project(tmp_path)
    SV.set_themes_on(proj, True)
    SV.add_set(proj, "Dark")
    SV.add_set(proj, "Red")
    for name in ("_stern", "_offered"):
        monkeypatch.setattr(ImageSetsService, name, lambda self: self.offer, raising=False)
    monkeypatch.setattr(ImageSetsService, "offer", True, raising=False)
    with web_app(tmp_path, mfr="bof") as w:
        _set_folder(w, proj)
        svc, sets = w.window.service("color"), w.window.service("imgsets")
        w.run(svc._load)
        w.run(sets.publish)
        assert svc._project == proj and not svc._on_display
        svc.proj, svc.w, svc.sets = proj, w, sets
        yield svc


def test_a_theme_look_opens_on_every_maker_with_themes(other_maker):
    """PAD-2572: it was refused off Stern, so the bar stayed on "Opening the look..." and no color glided."""
    bar, call = other_maker, other_maker.w.call
    before = _elsewhere(bar.proj)
    assert call("color.theme_look", 2, "Dark", False)
    bar.w.drain()
    st = bar.w.state("color")
    assert (st["theme_look"], st["per_file"], st["mode"]) == (2, True, "assets")
    call("color.preset", "bw")
    bar.w.drain()
    assert list(_looks(bar.proj)) == [SV.video_key(2)]
    assert _elsewhere(bar.proj) == before
    call("color.theme_look_done")
    bar.w.drain()
    st = bar.w.state("color")
    assert (st["theme_look"], st["per_file"], st["mode"]) == (0, False, "display")


def test_a_maker_without_themes_has_no_theme_look(other_maker):
    other_maker.sets.offer = False
    other_maker.w.run(other_maker.sets.publish)
    assert not other_maker.w.call("color.theme_look", 2, "Dark", False)
    assert other_maker.w.state("color")["per_file"] is False
