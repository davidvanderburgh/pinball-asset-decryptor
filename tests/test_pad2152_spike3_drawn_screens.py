"""PAD-2152: a mode's screens, meters, fades and flipper menus on every Spike 3 title.

On Spike 2 they are grafted into the title's HUD scene; on Spike 3 only Star Wars ELG's HUD scene was measured for
that (PAD-1284), so every other Spike 3 title refused the screen part. Now the build packs those screens into a picture
set beside mode.so (``modes.padgfx``, mode_drawn) with ``screens.cfg``, and the 64-bit runtime draws them itself
(PAD-2015's drawn screens): its "hud" role resolves to the set, so the modes' code runs unchanged.
"""
import glob
import os

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.plugins.stern import gfx_set
from pinball_decryptor.plugins.stern import mode_assets as MA
from pinball_decryptor.plugins.stern import mode_drawn as MD
from pinball_decryptor.plugins.stern import mode_meters as MM
from pinball_decryptor.plugins.stern import mode_menus as MN
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW

SDK = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk")
S3_PORTS = sorted(glob.glob(os.path.join(SDK, "ports", "spike3", "*.port")))


def _src():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        return f.read()


def _s3_profiles():
    return {k: p for k, p in MP.profiles().items() if p.arch == "a64"}


def test_every_spike3_port_takes_drawn_screens_elg_too():
    profs = _s3_profiles()
    assert len(profs) == len(S3_PORTS) >= 11
    for key, p in profs.items():
        assert p.can("screen"), key
        assert p.drawn_screens, key
    # ELG's HUD scene took a grafted screen, but it is drawn at twice the glass's scale: on the rig its meters ran
    # off the edge with no bars and the game's portraits covered the screen. Drawn, like the rest; no scene read.
    elg = profs["star_wars_elg_1_10_spike3"]
    assert elg.hud_scene and MW.scene_rels(elg)[0] == ""


def test_a_drawn_title_reads_no_hud_scene_and_spike2_is_unchanged():
    fallout = MP.profile("fallout_le_0_82_spike3")
    assert MW.scene_rels(fallout)[0] == ""
    assert not any(p.drawn_screens for p in MP.profiles().values() if p.arch != "a64")


def _menu_and_meters():
    screens = MN.menu_screens("PadMode_x_Menu1", [{"title": "PICK ONE", "color": MN.COLOR}])
    return screens


def test_the_plan_names_each_screen_its_layers_and_their_sheet_parts():
    screens = _menu_and_meters()
    cfg, pics = MD.plan(screens)
    lines = cfg.splitlines()
    assert lines[0] == "screens @" + MD.SET
    drawn = [l for l in lines if l.startswith("drawn ")]
    layers = [l for l in lines if l.startswith("drawn_layer ")]
    assert len(drawn) == len(screens)
    assert drawn[0].split()[1].startswith(screens[0]["name"] + "=p")
    names = {n for n, _a in pics}
    sizes = {n: a.shape for n, a in pics}
    for l in layers:
        f = l.split()
        node, pic = f[2].split("=")
        assert node.startswith(f[1]) and pic in names
        sx, sy, sw, sh = map(int, f[7:11])
        h, w = sizes[pic][:2]
        assert sx >= MD.EDGE and sy >= MD.EDGE and sx + sw + MD.EDGE <= w and sy + sh + MD.EDGE <= h
    for l in drawn + layers:
        assert all(len(t) <= MD.NAME_MAX for t in l.split()[1].split("="))


def test_same_pictures_are_packed_once():
    rows = [s for s in _menu_and_meters() if "_R" in s["name"] and "_" not in s["name"].split("_R")[-1]]
    assert len(rows) >= 2
    _cfg, pics = MD.plan(rows)
    assert len(pics) < 2 * len(rows)          # the rows share their picture and their bar's sheet


def test_a_meters_levels_go_on_one_sheet():
    screens = MM.meter_screens("PadMode_x", [{"label": "HP", "color": "#e02020", "at": None}]) \
        if hasattr(MM, "meter_screens") else None
    if screens is None:
        pytest.skip("mode_meters has no meter_screens")
    cfg, pics = MD.plan(screens)
    layers = [l for l in cfg.splitlines() if l.startswith("drawn_layer ")]
    assert len(layers) >= 10 and len({l.split()[2].split("=")[1] for l in layers}) <= 2


def test_too_long_a_name_is_refused():
    s = dict(_menu_and_meters()[0], name="P" * (MD.NAME_MAX + 1))
    with pytest.raises(MD.DrawnError):
        MD.plan([s])


def test_the_set_is_written_premultiplied_as_given(tmp_path):
    screens = _menu_and_meters()
    files = MD.write(screens, str(tmp_path))
    assert [n for n, _p in files] == [MD.SET, MD.CFG]
    got = gfx_set.read(open(files[0][1], "rb").read())
    assert got["pictures"] and all(p["premultiplied"] for p in got["pictures"])
    assert got["fonts"]                       # the words' font
    _cfg, pics = MD.plan(screens)
    first = dict(pics)[got["pictures"][0]["name"]]
    assert np.array_equal(np.frombuffer(got["pictures"][0]["rgba"], np.uint8).reshape(first.shape), first)


def test_gfx_set_as_is_keeps_premultiplied_bytes():
    a = np.zeros((2, 2, 4), np.uint8)
    a[0, 0] = (10, 20, 30, 40)                # premultiplied already: a straight-alpha pack would scale it again
    got = gfx_set.read(gfx_set.pack([("p", Image.fromarray(a, "RGBA"))], premultiplied=True, as_is=True))["pictures"][0]
    assert got["premultiplied"] and tuple(np.frombuffer(got["rgba"], np.uint8).reshape(2, 2, 4)[0, 0]) == (10, 20, 30, 40)


def test_the_build_writes_the_set_not_a_scene_on_a_drawn_title(tmp_path):
    import json
    from pinball_decryptor.plugins.stern import block_modes as BM
    from pinball_decryptor.plugins.stern import code_modes as CM
    project = str(tmp_path / "Fallout")
    os.makedirs(project)
    card = "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, card), "input_name": card}, f)
    slug, _p = BM.new_blocks_mode(project, "OPTIC")
    p = BM.load(project, slug)
    p.update({"screen": True, "vars": [{"name": "hp", "reset": "mode"}],
              "meters": [{"label": "HP", "color": "#e02020", "value": {"k": "var", "name": "hp"}}],
              "menus": [{"name": "PICK", "title": "PICK ONE", "items": ["A", "B"], "default": 1, "seconds": 10}]})
    BM.save(project, slug, BM.normalize(p))
    prof = MP.profile("fallout_le_0_82_spike3")
    b = MA.build(project, None, None, str(tmp_path / "out"), code=[(slug, CM.load(project, slug))], prof=prof)
    assert [n for n, _p in b.assets] == [MD.SET, MD.CFG] and not b.files
    assert all(os.path.dirname(p) == str(tmp_path / "out" / "padmode") for _n, p in b.assets)
    cfg = open(b.assets[1][1], encoding="utf-8").read()
    st = MM.stem(slug)
    for node in (st + "_Meter1", st + "_Menu1", st + "_Menu1_R1"):
        assert "drawn %s=" % node in cfg, node


def test_the_runtime_draws_the_modes_set_for_hud():
    src = _src()
    assert 'int pm_can(unsigned what) { return ((can | (drawn_hud[0] ? PM_CAN_SCREENS : 0u)) & what) == what; }' in src
    assert 'str_eq(where, "hud") ? drawn_hud : where' in src
    for fn in ("pm_node", "pm_text"):
        body = src[src.index("%s(const char *where" % fn):][:600]
        assert "where = drawn_where(where);" in body, fn
    arm = src[src.index("static void drawn_modes_arm(void)\n{"):][:4000]
    assert '"/usr/local/padmode/screens.cfg"' in src and '"/dump/screens.cfg"' in src
    for word in ('"drawn_layer "', '"drawn_words "', '"drawn "', '"screens @"'):
        assert word in arm, word
    assert src.index("drawn_modes_arm();") < src.index("coop_arm();", src.index("drawn_modes_arm();"))
    assert "char name[64];" in src[src.index("struct drawn_scr"):][:400]


def test_form_modes_ask_for_hud_on_a_drawn_title():
    prof = MP.profile("fallout_le_0_82_spike3")
    assert MP.profile("star_wars_elg_1_10_spike3").drawn_screens
    assert prof.drawn_screens and not prof.hud_scene
    src = open(MP.__file__, encoding="utf-8").read()
    assert '"screen_scene   %s" % ("hud" if p.drawn_screens else p.hud_scene)' in src


def test_as_is_still_premultiplies_the_fonts_atlas():
    """The rig's first run: the words came out as white boxes, their straight atlas flagged premultiplied."""
    from PIL import Image
    atlas = Image.new("RGBA", (4, 4), (255, 255, 255, 64))
    f = {"name": "F", "image": atlas, "size": 4, "line_h": 4, "ascent": 3, "glyphs": [(65, 0, 0, 4, 4, 0, 0, 4)]}
    got = gfx_set.read(gfx_set.pack([("p", Image.fromarray(np.zeros((2, 2, 4), np.uint8), "RGBA"))], fonts=[f], premultiplied=True, as_is=True))
    pic = [p for p in got["pictures"] if p["name"] == "F"][0]
    assert tuple(np.frombuffer(pic["rgba"], np.uint8).reshape(4, 4, 4)[0, 0]) == (64, 64, 64, 64)


def test_a_layer_belongs_to_the_screen_its_line_names():
    """The rig's first run: drawn_layer_add's sheet loop reused the parent's index, so every layer hung off entry 4."""
    body = _src()[_src().index("static void drawn_layer_add(const char *line)"):][:2200]
    assert "for (k = 0; k < 4; k++) d->src[k]" in body and "d->parent = i;" in body


def test_lay_out_on_the_screen_says_the_app_places_it_on_a_drawn_title(tmp_path):
    """No HUD scene to open the editor on: the session says so plainly, and the page greys the button."""
    import json
    from pinball_decryptor.plugins.stern import block_modes as BM
    from pinball_decryptor.webui import scene_mode_layout as SML
    project = str(tmp_path / "Fallout")
    os.makedirs(project)
    card = "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, card), "input_name": card}, f)
    slug, _p = BM.new_blocks_mode(project, "OPTIC")
    p = BM.load(project, slug)
    p.update({"screen": True})
    BM.save(project, slug, BM.normalize(p))
    got = SML.ModeLayoutMixin._mlay_build(object.__new__(SML.ModeLayoutMixin), project, slug)
    assert got == "on this game the app places a mode's screen itself"
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py = open(os.path.join(here, "pinball_decryptor", "webui", "tabs", "modes.py"), encoding="utf-8").read()
    js = open(os.path.join(here, "pinball_decryptor", "webui", "static", "js", "tabs", "modes.js"), encoding="utf-8").read()
    assert '"drawn_screens": bool(getattr(p, "drawn_screens", False))' in py
    assert js.count("(s.profile || {}).drawn_screens ? DRAWN_PLACED") == 2
