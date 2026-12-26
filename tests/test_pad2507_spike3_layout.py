"""PAD-2507: a Spike 3 mode's title, value and timer go where the person puts them.

The runtime draws those screens (PAD-2152), so they take the box keys the other makers' modes have (``panel_at`` ...),
kept beside Spike 2's numbers in ``screen_layout``: mode_boxes turns them into the drawn screen's numbers, the runtime
draws a timer as a second line of words, and the Modes tab opens the layout editor on the display."""
import json
import os

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import code_modes as CM
from pinball_decryptor.plugins.stern import mode_assets as MA
from pinball_decryptor.plugins.stern import mode_boxes as MX
from pinball_decryptor.plugins.stern import mode_drawn as MD
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.webui import modes_s3_layout as S3L

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(HERE, "tools", "spike2_emu", "modes", "sdk")
CARD = "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
MOVED = {"panel_at": "4 6 40 36", "title_at": "6 56 88 36", "value_at": "50 8 46 24", "timer_at": "155 10 40 60"}


def _text(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def prof():
    return MP.profile("fallout_le_0_82_spike3")


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "Fallout"
    p.mkdir()
    (p / ".extract_source.json").write_text(json.dumps({"input_path": str(p / CARD), "input_name": CARD}), "utf-8")
    return str(p)


def _form(project, prof, layout=None, **more):
    shot = prof.shots[0][0]
    spec = MP.ModeSpec(name="MOVED ONE", title=prof.key, start_shot=shot, scoring_shots=[shot])
    for k, v in dict(more, screen=True, screen_layout=dict(layout or {})).items():
        setattr(spec, k, v)
    MP.save(project, "moved_one", spec)
    return spec


def _blocks(project, **more):
    slug, _p = BM.new_blocks_mode(project, "OPTIC")
    p = BM.load(project, slug)
    p.update(dict({"screen": True, "seconds": 30}, **more))
    BM.save(project, slug, BM.normalize(p))
    return slug


def _plan(project, prof, spec, slug="moved_one"):
    screen = MA.laid_out(MA.form_screen(project, slug, spec), project, slug, spec, prof)
    return screen, [ln for ln in MD.plan([screen])[0].splitlines() if ln.startswith("drawn")]


# ------------------------------------------------------------------ the build
def test_with_nothing_placed_the_screen_and_the_code_are_as_before(project, prof):
    spec = _form(project, prof)
    raw = MA.form_screen(project, "moved_one", spec)
    now = MA.laid_out(MA.form_screen(project, "moved_one", spec), project, "moved_one", spec, prof)
    assert MD.plan([raw])[0] == MD.plan([now])[0]
    assert np.array_equal(raw["art_rgba"], now["art_rgba"])
    assert "screen_timer" not in MP.runtime_cfg(spec, "moved_one")
    slug = _blocks(project)
    assert "timer_words" not in open(CM.source_path(project, slug), encoding="utf-8").read()


def test_every_box_reaches_the_drawn_screen(project, prof):
    """Each box in display pixels: the words' middle, size and widest, worked back from the numbers the runtime reads."""
    spec = _form(project, prof, MOVED)
    screen, lines = _plan(project, prof, spec)
    lines = [ln for ln in lines if not ln.startswith("drawn_words")]
    assert len(lines) == 2
    d = lines[0].split()
    x, y, wx, wy, ws, scale = [int(v) / 10.0 for v in d[2:6]] + [int(v) / 1000.0 for v in d[6:8]]
    fit = int(d[-1]) / 10.0
    panel = (0.04 * 1360, 0.06 * 768, 0.40 * 1360, 0.36 * 768)
    h, w = screen["art_rgba"].shape[:2]
    assert scale == 1.0
    assert abs(x - panel[0]) < 6 and abs(y - panel[1]) < 6 and abs(w - panel[2]) < 12 and abs(h - panel[3]) < 12
    value = MX._px((50, 8, 46, 24), panel)
    assert abs(x + wx + w * ws / 2 - (value[0] + value[2] / 2)) < 1.5
    assert abs(y + wy - (value[1] + value[3] / 2)) < 1.5
    assert abs(ws * MX.WORDS_PX - value[3]) < 0.5 and abs(fit - value[2]) < 0.5
    t = lines[1].split()
    assert t[0] == "drawn_text" and t[1] == d[1].split("=")[0] and t[2] == MX.timer_name("moved_one")
    timer = MX._px((155, 10, 40, 60), panel)
    got = [int(v) / 10.0 for v in t[3:7]]
    assert np.allclose(got, [timer[0] + timer[2] / 2 - x, timer[1] + timer[3] / 2 - y, timer[3], timer[2]], atol=0.2)


def test_the_title_is_lettered_in_its_box(project, prof):
    def ink(layout):
        spec = _form(project, prof, layout, title_color="#ff0000", panel_color="#0000ff")
        a = _plan(project, prof, spec)[0]["art_rgba"].astype(int)
        inner = a[20:-20, 20:-20]
        ys, _xs = np.nonzero((inner[..., 0] > 200) & (inner[..., 2] < 60))
        return ys.mean() / inner.shape[0]
    low = ink({"panel_at": "4 6 40 36", "title_at": "10 60 80 30"})
    high = ink({"panel_at": "4 6 40 36", "title_at": "10 10 80 30"})
    assert high < 0.4 < 0.6 < low


def test_one_moved_box_leaves_the_others_where_they_were(project, prof):
    plain = _plan(project, prof, _form(project, prof))[1][0].split()
    value = _plan(project, prof, _form(project, prof, {"value_at": "0 200 100 40"}))[1][0].split()
    assert value[1:4] == plain[1:4] and value[4:6] != plain[4:6]


def test_a_timer_needs_a_clock_and_a_place(project, prof):
    spec = _form(project, prof, {"timer_at": "0 0 20 20"}, seconds=30)
    assert "screen_timer   " + MX.timer_path("moved_one") in MP.runtime_cfg(spec, "moved_one")
    spec.seconds, spec.game_modes = 30, "own_game"
    assert not MX.has_clock(project, "moved_one", spec)
    assert not _plan(project, prof, spec)[0].get("texts")


def test_spike2_reads_its_numbers_and_not_the_boxes(project):
    p2 = next(p for p in MP.profiles().values() if p.arch != "a64" and p.can("screen"))
    spec = _form(project, p2, dict(MOVED, x=10))
    got = MA.laid_out(MA.form_screen(project, "moved_one", spec), project, "moved_one", spec, p2)
    want = MA.with_layout(MA.form_screen(project, "moved_one", spec), {"x": 10})
    assert (got["x"], got["y"], got.get("texts"), got.get("words_fit")) == (want["x"], want["y"], None, None)
    assert np.array_equal(got["art_rgba"], want["art_rgba"])
    assert "screen_timer" not in MP.runtime_cfg(spec, "moved_one")


def test_a_box_that_does_not_read_is_named():
    assert not MA.layout_problems(MOVED)
    assert any("value_at" in p for p in MA.layout_problems({"value_at": "left"}))


# ------------------------------------------------------------------ the runtime
def test_the_runtime_draws_a_timer_with_its_screen_and_the_modes_write_it():
    src = _text("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    assert '"drawn_text ' in src
    mf = _text("tools", "spike2_emu", "modes", "sdk", "mode_file.c")
    assert 'TEXT("screen_timer", screen_timer)' in mf and "timer_words(M);" in mf


# ------------------------------------------------------------------ the editor
class _Tab(S3L.S3LayoutMixin):
    def __init__(self, project, prof):
        self._p, self._profile, self.state, self.changed = project, prof, {}, []

    def project(self):
        return self._p

    def set(self, **k):
        self.state.update(k)

    def layout_changed(self, slug):
        self.changed.append(slug)

    def els(self):
        return {e["key"]: e for e in self.state["s3_layout"]["elements"]}


def test_the_editor_shows_and_moves_a_form_modes_screen(project, prof):
    _form(project, prof, {"x": 12}, seconds=30)
    tab = _Tab(project, prof)
    assert tab._s3_open("moved_one") == (True, "")
    els = tab.els()
    assert list(els) == ["panel_at", "title_at", "value_at", "timer_at"]
    assert els["title_at"]["text"] == "MOVED ONE" and els["value_at"]["parent"] == "panel_at"
    assert els["timer_at"]["ghost"] and not els["timer_at"]["set"]
    tab.s3_place("mode", "timer_at", [155, 10, 40, 60])
    tab.s3_place_many("mode", [["value_at", [50, 8, 46, 24]]])
    saved = MP.load(os.path.join(MP.mode_folder(project, "moved_one"), MP.MODE_FILE)).screen_layout
    assert saved == {"x": 12, "timer_at": "155 10 40 60", "value_at": "50 8 46 24"}
    assert not tab.els()["timer_at"]["ghost"] and tab.changed == ["moved_one"] * 2
    tab.s3_place("mode", "timer_at", None)
    assert tab.els()["timer_at"]["ghost"]
    with pytest.raises(ValueError):
        tab.s3_place("mode", "x", [1, 2, 3, 4])
    tab.s3_layout_close()
    assert tab.state["s3_layout"] is None


def test_placing_a_blocks_modes_timer_writes_it_into_its_code(project, prof):
    slug = _blocks(project)
    tab = _Tab(project, prof)
    assert tab._s3_open(slug)[0]
    tab.s3_place("mode", "timer_at", [0, 150, 30, 40])
    src = open(CM.source_path(project, slug), encoding="utf-8").read()
    assert 'pm_text("hud", "%s")' % MX.timer_path(slug) in src and "    timer_words();" in src
    tab.s3_place("mode", "timer_at", None)
    assert "timer_words" not in open(CM.source_path(project, slug), encoding="utf-8").read()


def test_words_over_the_video_are_placed_on_the_display(project, prof):
    """No panel to see: the boxes shown are the display's, saved in the panel's percent as the build reads them."""
    slug = _blocks(project, screen_style="words")
    tab = _Tab(project, prof)
    assert tab._s3_open(slug)[0]
    assert "panel_at" not in tab.els() and "points" in tab.els()
    tab.s3_place("mode", "value_at", [10, 20, 50, 10])
    tab.s3_place("mode", "points", [5, 5, 40, 10])
    assert np.allclose(tab.els()["value_at"]["box"], [10, 20, 50, 10], atol=0.05)
    spec = CM.load(project, slug)
    assert spec.points_layout == {"panel_at": "5 5 40 10"} and set(spec.screen_layout) == {"value_at"}
    assert S3L.is_set(spec)


def test_a_mode_with_no_screen_says_so(project, prof):
    slug = _blocks(project, screen=False)
    ok, why = _Tab(project, prof)._s3_open(slug)
    assert not ok and "tick Show a screen first" in why


def test_the_page_opens_it_and_scenes_keeps_the_boxes():
    js = _text("pinball_decryptor", "webui", "static", "js", "tabs", "modes.js")
    assert "<${ScreenLayoutDialog} lay=${s.s3_layout}" in js and "DRAWN_PLACED" not in js
    assert 'ns="s3"' in _text("pinball_decryptor", "webui", "static", "js", "tabs", "modes_dialogs.js")
    assert "if n in MX.KEYS}, **v)" in _text("pinball_decryptor", "webui", "scene_mode_layout.py")
