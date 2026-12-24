"""Chosen differences saved as a pack and merged from it (Simon, 2026-12-22: "loadable packs of the
differences")."""
import json
import os
import zipfile

import pytest

from pinball_decryptor.core import project_compare as PC, project_merge as PM, project_pack as PK, staged_changes
from tests.test_compare_projects import CARD, _pic, _rows, _stamp, _tree, make  # noqa: F401
from tests.test_merge_projects import BLUE, GRAY_LOOK, GREY, MOVE, RED, _frames, _ids, _seen, _theme, _with_frames


def _pack(cmp, ids, tmp_path, name="Night look"):
    path = str(tmp_path / (name + PK.EXT))
    PK.write(cmp, ids, path)
    return path, PK.unpack(path, str(tmp_path / "opened"))


def _staged(root, **kw):
    staged_changes.save(root, dict(staged_changes.load(root) or {}, **kw))


def test_a_pack_lists_and_merges_what_was_ticked(make, tmp_path):
    a = make("a", one=_pic(GREY), two=_pic(GREY))
    b = make("b", _tree(rgba=(1, 0, 0, 1), at=(50, 60), scale=2.0), one=_pic(RED), two=_pic(RED), mine=_pic(BLUE))
    cmp, was = PC.Comparison(a, b), _stamp(b)
    path, there = _pack(cmp, [_rows(cmp.pictures)["one.png"]["id"]] + _ids(cmp, "s"), tmp_path)
    assert _stamp(b) == was
    assert {k: n for k, n in PK.about(path)["rows"].items() if n} == {"pictures": 1, "scenes": 1}
    got = PC.Comparison(a, there)
    assert set(_rows(got.pictures)) == {"one.png"} and len(got.scenes["rows"]) == 1 and got.themes is None
    assert [d["text"] for d in got.scenes["rows"][0]["details"]] == [d["text"] for d in cmp.scenes["rows"][0]["details"]]
    out = PM.merge(got, _ids(got))
    assert out["left"] == {} and out["cmp"].pictures["rows"] == [] == out["cmp"].scenes["rows"]
    now = PC.Comparison(a, b)                            # and against the project itself
    assert set(_rows(now.pictures)) == {"two.png", "mine.png"} and now.scenes["rows"] == []


def test_a_pack_holds_only_what_the_rows_show(make, tmp_path):
    a = make("a", one=_pic(GREY), two=_pic(GREY))
    b = make("b", one=_pic(RED), two=_pic(RED))
    own = tmp_path / "Pat Smith" / "my pick.png"
    own.parent.mkdir()
    _pic(BLUE).save(own)
    _staged(b, image={"images/one.png": str(own), "images/two.png": str(own)}, extras={"ssh": "secret"},
            replacement_names={"images/one.png": "Pat.png"})
    cmp = PC.Comparison(a, b)
    path, there = _pack(cmp, [_rows(cmp.pictures)["one.png"]["id"]], tmp_path)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        text = b"".join(z.read(n) for n in names if not n.endswith(".png"))
    assert sorted(n for n in names if n.endswith(".png")) == ["Pack files/0/my pick.png", "images/one.png"]
    assert b"Pat Smith" not in text and b"Pat.png" not in text and b"secret" not in text and b"two.png" not in text
    got = PC.Comparison(a, there)
    out = PM.merge(got, _ids(got))
    assert out["left"] == {} and PC._apart(PC.Side(a), "one.png", PC.Side(b), "one.png")[0] == ""
    pick = staged_changes.load(a)["image"]["images/one.png"]
    assert pick.startswith(a) and os.path.isfile(pick)   # nothing in the project points into the opened pack


def test_frames_and_themes_go_with_a_scene(make, tmp_path):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a = _frames(make("a", _with_frames(_tree())), GREY, GREY)
    b = _frames(make("b", _with_frames(_tree(at=(50, 60)))), GREY, RED)
    own = str(tmp_path / "own.png")
    _pic(BLUE).save(own)
    _theme(b, "Night", [MOVE], {"images/scene_textures/logo.png": (own, False, None)},
           {CARD + "#2": {"on": True, "profile": GRAY_LOOK}})
    cmp = PC.Comparison(a, b)
    _path, there = _pack(cmp, _ids(cmp, "s"), tmp_path)
    got = PC.Comparison(a, there)
    ids = _ids(got, "s")
    assert [(e["n"], e["name"]) for e in PM.themes_of(got, ids)] == [(2, "Night")]
    out = PM.merge(got, ids, themes={2: 0})
    assert out["left"] == {} and [(t["name"], t["left"]) for t in out["themes"]] == [("Night", {})]
    assert PC.Comparison(a, b).scenes["rows"] == [] and SV.set_names(a) == ["Standard", "Night"]
    assert PC.scene_apart(_seen(a, 2), CARD, _seen(b, 2), CARD) == {}


def test_a_themes_own_rows_go_in_a_pack(make, tmp_path):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"not a video, only bytes")
    for root in (a, b):
        os.makedirs(os.path.join(root, "video"), exist_ok=True)
        with open(os.path.join(root, "video", "intro.mp4"), "wb") as f:
            f.write(b"stock")
    _theme(b, "Night", [MOVE])
    SV.set_clip(b, 2, "video/intro.mp4", str(clip))
    cmp = PC.Comparison(a, b)
    rows = {r["kind"]: r["id"] for r in cmp.themes["rows"]}
    _path, there = _pack(cmp, [rows["clip"]], tmp_path)
    got = PC.Comparison(a, there)
    assert [(r["kind"], r["no"]) for r in got.themes["rows"]] == [("clip", "")]
    PM.merge(got, [got.themes["rows"][0]["id"]])
    (mine,) = SV.set_clips(a, 2).values()
    assert open(mine, "rb").read() == clip.read_bytes() and mine.startswith(a)


def test_what_is_not_a_pack_is_refused(make, tmp_path):
    bad = tmp_path / ("x" + PK.EXT)
    bad.write_bytes(b"nothing")
    for data in (None, {"kind": "other", "only": {}}, {"kind": PK.KIND, "version": PK.VERSION + 1, "only": {}}):
        if data is not None:
            with zipfile.ZipFile(bad, "w") as z:
                z.writestr(PK.MANIFEST, json.dumps(data))
        with pytest.raises(PK.PackError):
            PK.unpack(str(bad), str(tmp_path / "o"))
    assert PK.only_of(make("plain")) is None


@pytest.mark.parametrize("name", ["../out.txt", "a/../../out.txt", "C:/out.txt", "/out.txt"])
def test_a_pack_cannot_write_outside_itself(tmp_path, name):
    path = tmp_path / ("x" + PK.EXT)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(PK.MANIFEST, json.dumps({"kind": PK.KIND, "version": 1, "only": {}}))
        z.writestr(name, "x")
    with pytest.raises(PK.PackError):
        PK.unpack(str(path), str(tmp_path / "o"))


def test_a_pack_names_no_file_of_this_pc(tmp_path):
    home = str(tmp_path)
    data = {"image": {"images/a.png": "C:/private/a.png", "images/b.png": "@pack/Pack files/0/b.png",
                      "images/c.png": "@pack/../../c.png"}, "x": ["/etc/passwd" if os.name != "nt" else "D:\\x"]}
    got = PK._own_files(data, home)
    assert got == {"image": {"images/b.png": os.path.join(home, "Pack files", "0", "b.png")}, "x": []}


@pytest.mark.parametrize("rel", [PK.MANIFEST, "images/scene_textures/scene_edits.json"])
def test_a_pack_whose_lists_name_a_file_outside_it_is_refused(tmp_path, rel):
    # PR #110 review: only the names of the files in the pack were checked, not those its lists give
    path = tmp_path / ("x" + PK.EXT)
    man = {"kind": PK.KIND, "version": 1, "only": {}}
    bad = {"kind": PK.KIND, "version": 1, "only": {"video": ["video/../../../secret.mp4"]}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(PK.MANIFEST, json.dumps(bad if rel == PK.MANIFEST else man))
        if rel != PK.MANIFEST:
            z.writestr(rel, json.dumps({"/a/../../scene": {}}))
    with pytest.raises(PK.PackError, match="outside itself"):
        PK.unpack(str(path), str(tmp_path / "o"))


def test_a_packs_settings_lose_a_key_that_leads_outside(tmp_path):
    got = PK._own_files({"slots": {"audio/../../x.wav": {"gain": 1}, "audio/idx0001.wav": {"gain": 2}}}, str(tmp_path))
    assert got == {"slots": {"audio/idx0001.wav": {"gain": 2}}}
