"""PAD-2256: a theme's own scene edits in the Write, in a theme file, and in a reset."""
import os
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from pinball_decryptor.core import colour_profile as cp, project_carry, project_reset, staged_changes     # noqa: E402
from pinball_decryptor.plugins.stern import engine, mode_write, scene_edit as SE     # noqa: E402
from pinball_decryptor.plugins.stern import scene_variants as SV, theme_file as TF                         # noqa: E402
from pinball_decryptor.webui import write_scan                                                             # noqa: E402
from tests.test_theme_keep_size import NODE, RAD_PATH, TREL, _build, _setup                                # noqa: E402

CARD2 = "/gz/assets/" + "d" * 40 + "/scene.radium"
RED = {"on": True, "profile": cp._profile_dict(cp.Profile(name="Red", gain=(1.4, 0.6, 0.6)))}
ADDED = "scene_textures/added/logo.png"


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    monkeypatch.setattr(engine, "_image_grow_gate", lambda d: (True, ""))
    monkeypatch.setattr(mode_write, "lookup", lambda reader, card: dict(NODE) if card == RAD_PATH else None)


def _move(dx, node=52):
    return [{"op": "move", "node": node, "dx": dx, "dy": 0}]




def test_the_write_builds_the_theme_s_edits_in_place_of_theme_1_s(tmp_path):
    p, data, _fill, icon = _setup(tmp_path)
    SV.set_picture(p, 2, TREL, None)
    SE.save(p, {RAD_PATH: _move(1)})
    assert not (SV.load(p) or {}).get("scenes")                     # theme 1's edits: nothing of its own to build
    SE.own_copy(SE.theme_dir(p, 2), RAD_PATH)
    assert _build(tmp_path, p, data)[0] is None                     # the same edits: none either
    SE.save(SE.theme_dir(p, 2), {RAD_PATH: _move(5)})
    five, said = _build(tmp_path, p, data)
    assert five is not None and five != data and any("1 scene(s) with scene edits of its own" in m for m in said)
    assert SE.load(p) == {RAD_PATH: _move(1)}


def test_a_theme_with_its_edits_taken_away_shows_the_game_s_scene(tmp_path):
    p, data, _fill, _icon = _setup(tmp_path)
    SV.set_picture(p, 2, TREL, None)
    SE.save(p, {RAD_PATH: _move(5)})
    SV.put_scene_edits(p, 2, {RAD_PATH: {"edits": []}})
    assert _build(tmp_path, p, data)[0] == data


def test_the_theme_s_picture_and_its_edits_go_in_together(tmp_path):
    p, data, _fill, icon = _setup(tmp_path)
    alone, _s = _build(tmp_path, p, data)
    SV.put_scene_edits(p, 2, {RAD_PATH: {"edits": _move(5)}})
    both, _s = _build(tmp_path, p, data)
    assert both is not None and both != alone
    pic = alone[icon:icon + 128]
    assert pic != data[icon:icon + 128] and pic in both            # the theme's picture, in the theme's layout


def test_scene_edits_alone_do_not_ask_for_the_image_set_row():
    own = {"scenes": {RAD_PATH: {2: {"edits": _move(5)}}}}
    assert not SV.scene_files(own)
    assert SV.scene_files({"scenes": {RAD_PATH: {2: {"file": "x.radium"}}}})


def _themed(tmp_path, name="src"):
    p = str(tmp_path / name)
    os.makedirs(os.path.join(p, "images", "scene_textures", "added"))
    staged_changes.save(p, {})
    SV.set_themes_on(p, True)
    assert SV.add_set(p, "Mono") == 2
    return p


def _added(p, data, rel=ADDED):
    with open(os.path.join(p, "images", *rel.split("/")), "wb") as f:
        f.write(data)


def _full(tmp_path):
    p = _themed(tmp_path)
    _added(p, b"their logo")
    add = {"op": "add_picture", "id": 900001, "image": ADDED, "name": "Logo", "x": 1, "y": 1}
    SV.put_scene_edits(p, 2, {RAD_PATH: {"edits": _move(5) + [add]}, CARD2: {"edits": _move(2)}})
    SV.put_scene_looks(p, 2, {ADDED: RED, cp.text_rel(CARD2, 52): RED})
    return p


def test_a_theme_file_carries_the_scene_edits(tmp_path):
    src = _full(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    assert len(TF.save(src, 2, out, pictures=False)["scenes"]) == 2
    dst = _themed(tmp_path, "dst")
    SE.save(dst, {RAD_PATH: _move(1)})
    _added(dst, b"my logo")                                         # another picture of that name
    info = TF.check(dst, out)
    assert info["scenes"] == 2 and info["conflicts"] == []
    got = TF.load(dst, out)
    n = got["n"]
    assert n == 3 and not got["skipped"]
    ops = SE.load(SE.theme_dir(dst, n))
    new = ops[RAD_PATH][1]["image"]
    assert new != ADDED and ops[RAD_PATH][0] == _move(5)[0] and ops[CARD2] == _move(2)
    with open(os.path.join(dst, "images", *new.split("/")), "rb") as f:
        assert f.read() == b"their logo"
    with open(os.path.join(dst, "images", *ADDED.split("/")), "rb") as f:
        assert f.read() == b"my logo"
    assert SV.scene_looks(dst, n) == {new: RED, cp.text_rel(CARD2, 52): RED}
    assert SE.load(dst) == {RAD_PATH: _move(1)} and not SV.scene_edits(dst, 2)
    assert not os.path.isdir(os.path.join(dst, TF.FILES_DIR))       # the added picture is no theme picture
    # the same theme again: nothing to ask, though its picture has another name here
    assert TF.check(dst, out, into=n)["conflicts"] == []


def test_loading_a_theme_file_over_a_theme_asks_per_scene(tmp_path):
    src = _full(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    other = CARD2.replace("d" * 40, "e" * 40)
    SV.put_scene_edits(src, 2, dict(SV.scene_edits(src, 2), **{RAD_PATH: {"edits": _move(9)}, other: {"edits": _move(3)}}))
    ids = {c["id"]: c for c in TF.check(src, out, into=2)["conflicts"]}
    assert set(ids) == {"scene:" + RAD_PATH, "scene-:" + other}
    assert ids["scene:" + RAD_PATH]["mine"] == "1 edit" and ids["scene:" + RAD_PATH]["theirs"] == "2 edits"
    TF.load(src, out, into=2)                                       # no answers: kept
    assert SE.load(SE.theme_dir(src, 2))[RAD_PATH] == _move(9)
    got = TF.load(src, out, into=2, answers={k: "replace" for k in ids})
    assert not got["skipped"]
    assert set(SV.scene_edits(src, 2)) == {RAD_PATH, CARD2} and len(SE.load(SE.theme_dir(src, 2))[RAD_PATH]) == 2
    assert set(SV.scene_looks(src, 2)) == {ADDED, cp.text_rel(CARD2, 52)}


def test_a_theme_without_scene_edits_reads_saved_as_before(tmp_path):
    p = _themed(tmp_path)
    assert "scenes" not in TF.gather(p, 2)
    TF.remember(p, 2, "x.padtheme")
    assert TF.saved(p, 2)[0]
    SV.put_scene_edits(p, 2, {RAD_PATH: {"edits": _move(5)}})
    assert not TF.saved(p, 2)[0]


def test_a_reset_of_the_scenes_takes_the_themes_edits_too(tmp_path):
    p = _full(tmp_path)
    assert project_reset.counts(p)["scenes"] == 3
    project_reset.drop_records(p, {"scenes"})
    assert not SV.scene_edits(p, 2) and not SV.scene_looks(p, 2) and SV.set_names(p)[1] == "Mono"


def test_a_reset_of_the_colors_takes_the_themes_looks_too(tmp_path):
    p = _full(tmp_path)
    assert project_reset.counts(p)["colours"] == 2
    project_reset.drop_records(p, {"colours"})
    assert not SV.scene_looks(p, 2) and len(SV.scene_edits(p, 2)) == 2


def test_the_write_list_names_the_theme_s_edits(tmp_path):
    p = _full(tmp_path)
    rows = [r[0] for r in write_scan.theme_rows(SimpleNamespace(key="stern"), p)]
    assert len(rows) == 2 and all("its own scene edits" in r for r in rows)


def test_the_carry_to_a_new_extract_maps_the_exact_placing():
    val = {"names": ["a", "b"], "place": {"2": ["x"]}, "keep": {"2": ["x"]}, "scene_carried": {"2": {}},
           "scenes": {RAD_PATH: {"2": {"edits": []}}}}
    out, _lost = project_carry._themes_here(val, lambda rel: ["y"])
    assert out["place"] == out["keep"] == {"2": ["y"]} and "scene_carried" not in out and out["scenes"] == val["scenes"]


def test_the_runtime_reads_as_many_scene_copies_as_the_write_makes():
    import re
    with open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk",
                           "pad_mode_runtime.c"), encoding="utf-8") as f:
        assert int(re.search(r"SCNV_LINES\s*=?\s*(\d+)", f.read()).group(1)) == SV.MAX_VARIANTS


def test_a_spike_3_card_gets_the_theme_s_own_scene_too(tmp_path):
    p, data, _fill, _icon = _setup(tmp_path)
    SV.set_picture(p, 2, TREL, None)
    SV.put_scene_edits(p, 2, {RAD_PATH: {"edits": _move(5)}})
    built, _s = _build(tmp_path, p, data)
    assert built is not None and built != data
    src = tmp_path / "built.radium"
    src.write_bytes(built)
    sets = dict(SV.load(p), scenes={RAD_PATH: {2: {"file": str(src)}}})
    said = []
    cfg, files = SV.stage(p, sets, b"", lambda _card: data, str(tmp_path / "s3"), live=0x1234,
                          log=lambda m, *_a: said.append(m), arch="a64")
    assert len(files) == 1 and open(files[0], "rb").read() == built, said
    assert os.path.basename(files[0]) in open(cfg).read()
