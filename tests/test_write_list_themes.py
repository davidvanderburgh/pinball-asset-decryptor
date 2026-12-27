"""The Write tab's change list names the themes' changes (Simon, 2026-11-20: "theme changes in the Write tab's change
list"): a picture chosen for a theme, and a theme's own color profile, are each a pending row, and the scan's
fingerprint follows them so the list refreshes."""
import json
import types

import pytest

from pinball_decryptor.core import colour_profile as cp
from pinball_decryptor.plugins.stern import scene_variants as SV
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.webui import write_scan as W

from tests.test_image_sets_pictures import REL, _png, _project, _scene

pytest.importorskip("PIL.Image")

TREL = "images/" + REL


class _Stern:
    key = "stern"


def _themed(tmp_path):
    _data, off = _scene()
    p = _project(tmp_path, off)
    SV.set_themes_on(p, True)
    assert SV.add_set(p, "LIGHT") == 2
    assert SV.add_set(p, "NIGHT") == 3
    _tick_image_set(p, True)
    return p


def _tick_image_set(p, on, key="image_set"):
    data = SM.load(p)
    data["on"] = sorted(set(data["on"]) | {key}) if on else [k for k in data["on"] if k != key]
    SM.save(p, data)


def test_no_themes_no_rows(tmp_path):
    _data, off = _scene()
    p = _project(tmp_path, off)
    assert W.theme_rows(_Stern(), p) == []


def test_themes_with_nothing_changed_no_rows(tmp_path):
    p = _themed(tmp_path)
    assert W.theme_rows(_Stern(), p) == []


def test_a_picked_picture_is_a_row(tmp_path):
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    rows = W.theme_rows(_Stern(), p)
    assert len(rows) == 1
    label, kind, status, state = rows[0]
    assert label.startswith("theme 2 (LIGHT): " + TREL)
    assert "LIGHT-CARD.png" in label
    assert (kind, status, state) == ("png", W.PENDING_THEMES, "pending")


def test_an_own_color_profile_is_a_row(tmp_path):
    p = _themed(tmp_path)
    cp.store_own_profile(p, "images", SV.theme_key(3, TREL), cp.Profile(name="Red", gain=(1.0, 0.3, 0.3)))
    cp.set_asset_slot(p, "images", SV.theme_key(3, TREL), True)
    rows = W.theme_rows(_Stern(), p)
    assert len(rows) == 1 and rows[0][0].startswith("theme 3 (NIGHT): " + TREL)
    assert "own color profile" in rows[0][0]


def test_picked_and_profiled_is_one_row(tmp_path):
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    cp.set_asset_slot(p, "images", SV.theme_key(2, TREL), True)
    rows = W.theme_rows(_Stern(), p)
    assert len(rows) == 1
    assert "LIGHT-CARD.png" in rows[0][0] and "own color profile" in rows[0][0]


def test_not_stern_no_rows(tmp_path):
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))

    class _Other:
        key = "cgc"                         # no themes there (PAD-2497: Jersey Jack has them)
    assert W.theme_rows(_Other(), p) == []
    assert W.theme_rows(None, p) == []


def test_pending_rows_include_them(tmp_path, manufacturers_by_key):
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    rows = W.pending_rows(types.SimpleNamespace(), manufacturers_by_key["stern"], p, grow_on=True, direct=False)
    assert [r[0] for r in rows if r[2] == W.PENDING_THEMES] == [r[0] for r in W.theme_rows(_Stern(), p)]


def test_fingerprint_follows_a_pick(tmp_path):
    p = _themed(tmp_path)
    window = types.SimpleNamespace()
    before = W.fingerprint(window, p, 0, True)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    after = W.fingerprint(window, p, 0, True)
    assert before != after
    assert W.fingerprint(window, p, 0, True) == after


def test_image_set_unticked_the_rows_say_left_off(tmp_path):
    """The Write leaves the themes off a card whose Image Set row is unticked (engine): the rows say so."""
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    window = types.SimpleNamespace()
    on = W.fingerprint(window, p, 0, True)
    _tick_image_set(p, False)
    rows = W.theme_rows(_Stern(), p)
    assert len(rows) == 1 and rows[0][2] == W.PENDING_THEMES_OFF
    assert "Themes" in W.PENDING_THEMES_OFF
    assert W.fingerprint(window, p, 0, True) != on


def test_the_finished_write_names_the_themes():
    """Simon: a Write whose only change is a theme's pictures does not say "no changes" (the build record's
    ``themes``, engine)."""
    from pinball_decryptor.plugins.stern.pipeline import _write_summary_with_modes as summary
    assert summary((0, 0, 0, 0), {"themes": ["LIGHT"]}) == "1 theme(s) (LIGHT)"
    assert summary((0, 0, 2, 0), {"themes": ["LIGHT", "NIGHT"]}) == \
        "2 image(s) and 2 theme(s) (LIGHT, NIGHT)"
    assert summary((0, 0, 2, 0), {"names": ["M1"], "themes": ["LIGHT"]}).endswith(
        "and 1 theme(s) (LIGHT)")
    assert summary((0, 0, 0, 0), {}) == "no changes"


def _spike3(monkeypatch):
    from pinball_decryptor.webui.tabs import lights
    monkeypatch.setattr(lights, "project_from_spike3", lambda project: bool(project))


def test_a_spike3_project_lists_the_whole_theme(tmp_path, monkeypatch):
    """PAD-2377: a Spike 3 card takes a theme's video look and music too, so its list is Spike 2's."""
    p = _themed(tmp_path)
    SV.set_picture(p, 2, TREL, _png(tmp_path / "LIGHT-CARD.png", (200, 200, 200, 255)))
    SV.set_video_on(p, 3, True)
    _tick_image_set(p, True, "themes")
    rows = W.theme_rows(_Stern(), p)
    assert len(rows) == 2
    _spike3(monkeypatch)
    assert W.theme_rows(_Stern(), p) == rows
    _tick_image_set(p, False)
    assert [r[2] for r in W.theme_rows(_Stern(), p)] == [W.PENDING_THEMES] * 2
    _tick_image_set(p, True)
    _tick_image_set(p, False, "themes")                 # Image Set alone carries the pictures only
    assert sorted(r[2] for r in W.theme_rows(_Stern(), p)) == sorted([W.PENDING_THEMES, W.PENDING_THEMES_OFF])


def test_a_moved_card_is_known_by_its_name(tmp_path):
    from pinball_decryptor.webui.tabs.lights import project_from_spike3
    for n, (name, want) in enumerate((("star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw", True),
                                      ("godzilla_le-1_20_0.Release.8G.sdcard.raw", False))):
        d = tmp_path / str(n)
        d.mkdir()
        gone = str(tmp_path / "gone" / name)
        (d / ".extract_source.json").write_text(json.dumps({"input_path": gone}), encoding="utf-8")
        assert project_from_spike3(str(d)) is want
    assert project_from_spike3("") is False


def test_the_themes_tab_on_a_spike3_project(tmp_path, monkeypatch):
    """PAD-2377: the tab is Spike 2's there too: it ticks the Themes row and keeps the video look being edited open."""
    from pinball_decryptor.webui.tabs.themes import ThemesService
    p = _themed(tmp_path)
    ticked = []
    svc = types.SimpleNamespace(set_row=lambda key, on: ticked.append((key, on)) or True)
    tab = ThemesService.__new__(ThemesService)
    state = {}
    tab.window = types.SimpleNamespace(service=lambda ns: svc if ns == "svcmenu" else None, current_mfr=_Stern())
    tab.set = state.update
    tab.get = lambda k, d=None: state.get(k, d)
    tab._project = lambda: p
    tab.publish()
    tab._tick_row(True)
    assert ticked == [("themes", True)]
    _spike3(monkeypatch)
    state["edit"] = 2
    _tick_image_set(p, True, "themes")
    tab.publish()
    tab._tick_row(True)
    assert state["edit"] == 2 and state["rows"]["themes"] is True
    assert ticked == [("themes", True)] * 2
