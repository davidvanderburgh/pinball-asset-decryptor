"""Simon (2026-12-21): a scene saved from one card's project looks the same loaded on another's.

His Kaiju Battle Select, saved from a project of the Heisei card (a card Nathan built: a title
and seven name pictures of his own, the cards drawn bigger, a game line hidden) and loaded on a
project of the stock 1.17 card, had no title, the game's padlocks and line back and every card
off by 26,52 px at 88 %: the file carried the edits made on top of the scene, never the scene.

What has to hold:

* a save carries the scene as it looks (every part's place, timeline, colour and picture);
* a load on another card's project adds after the file's edits what makes it look the same:
  parts placed as saved, parts the card lacks added with their pictures, pictures that differ
  picked, the parts in the saved order;
* a picture of another size or shape here lands on the same pixels as it did where saved;
* a load on the project it was saved from changes nothing;
* the Write puts the same on the card (the ``look`` edit, an added part's timeline).
"""
import json
import zipfile

from PIL import Image

from pinball_decryptor.plugins.stern import scene_edit as X, scene_share as S, scene_tree as T
from tests.test_gui_scene_editor import CARD, _seed
from tests.test_stern_scene_tree import scene

MOVES = [{"op": "move", "node": 50, "dx": 12.0, "dy": 0.0},
         {"op": "move", "node": 53, "dx": -4.0, "dy": 9.0}]
# what the card the file is saved from was built with: a part of its own, a part hidden,
# another one moved
EXTRA = {"id": 900, "name": "PAD_Extra", "kf": [[1, 1], [8, 0]], "col": [],
         "tr": [[1, [2.0, 0.0, 0.0, 2.0, 40.0, 30.0]], [6, [2.0, 0.0, 0.0, 2.0, 60.0, 30.0]]],
         "comps": [[1, 901]]}


def _his_card(folder):
    """A project of a card a Write built with changes of its own (the Heisei card)."""
    _seed(folder)
    tex = folder / "images" / "scene_textures"
    Image.new("RGBA", (30, 20), (10, 200, 10, 255)).save(str(tex / "radimg_PAD_Extra_30x20_aa.png"))
    path = tex / "scene_tree.json"
    trees = json.loads(path.read_text(encoding="utf-8"))
    man = trees[CARD]
    man["objects"]["901"] = {"kind": "Bitmap", "w": 30, "h": 20, "tex": None,
                             "image": "scene_textures/radimg_PAD_Extra_30x20_aa.png"}
    man["root"]["kids"].append(json.loads(json.dumps(EXTRA)))
    for n in man["root"]["kids"]:
        if n["id"] == 51:
            n["kf"] = [[1, 0]]
        if n["id"] == 52:
            n["tr"] = [[1, [1.0, 0.0, 0.0, 1.0, 300.0, 40.0]]]
    path.write_text(json.dumps(trees), encoding="utf-8")


def _shown(folder):
    trees = X.trees_of(str(folder))
    return X.apply_manifest(trees[CARD], X.load(str(folder)).get(CARD) or [])[0]


def _parts(man):
    return {r["name"]: r for r in X.look_of(man)["nodes"]}


def _load(folder, zp):
    """The Scenes tab's load, its questions answered "replace"."""
    trees = X.trees_of(str(folder))
    extras = S.localise(str(folder), S.read_extras(zp), trees, moved={})
    renamed = {}
    got, _missing = X.import_edits(str(folder), zp, trees.keys(), renamed=renamed)
    plans, pics, cols = X.load_looks(str(folder), zp, trees, list(got),
                                     replaced=extras["pictures"])
    extras["pictures"].update(pics)
    extras["added"].update(cols)
    S.import_extras(str(folder), zp, extras, renamed=renamed, cards_here=trees.keys())
    return plans


def _saved(tmp_path):
    his = tmp_path / "his"
    _his_card(his)
    X.save(str(his), {CARD: MOVES})
    zp = str(tmp_path / "his scenes.zip")
    S.export_all(str(his), zp, None, X.trees_of(str(his)))
    return his, zp


def test_the_save_carries_the_scene_and_its_pictures(tmp_path):
    _his, zp = _saved(tmp_path)
    looks = X.read_looks(zp)
    assert list(looks) == [CARD]
    names = {r["name"]: r for r in looks[CARD]["nodes"]}
    assert names["PAD_Extra"]["tr"] == EXTRA["tr"]
    assert names["Tile_1"]["kf"] == [[1, 0]]
    with zipfile.ZipFile(zp) as z:
        assert names["PAD_Extra"]["pic"]["file"] in z.namelist()


def test_another_cards_project_looks_the_same(tmp_path):
    his, zp = _saved(tmp_path)
    mine = tmp_path / "mine"
    _seed(mine)
    plans = _load(mine, zp)
    assert plans[CARD]["added"] == ["PAD_Extra"]
    want, got = _parts(_shown(his)), _parts(_shown(mine))
    for name, rec in want.items():
        assert name in got, name
        assert X._same_tracks(got[name]["tr"], rec["tr"]), name
        assert got[name]["kf"] == rec["kf"], name
    # in the saved order
    order = [r["name"] for r in X.look_of(_shown(his))["nodes"] if r["parent"] is None]
    assert [r["name"] for r in X.look_of(_shown(mine))["nodes"] if r["parent"] is None] == order
    # and its picture came with it
    added = [op for op in X.load(str(mine))[CARD] if op["op"] == "add_picture"]
    assert (mine / "images" / added[0]["image"]).is_file()


def test_the_project_it_was_saved_from_is_left_as_it_is(tmp_path):
    his, zp = _saved(tmp_path)
    same = tmp_path / "same"
    _his_card(same)
    plans = _load(same, zp)
    assert plans == {}
    assert X.load(str(same))[CARD] == MOVES


def test_a_picture_of_another_size_lands_on_the_same_pixels():
    """Saved: a 100 x 50 picture kept at its own size, fitted into a 40 x 40 bitmap.  Here: the
    same picture in a 30 x 60 bitmap, fitted again - every pixel lands where it did."""
    saved_drawn, saved_fit = X._drawn_map((100, 50), (40, 40), True, True, 40, 40)
    rec = {"tr": [[1, [1.5, 0.0, 0.0, 1.5, 200.0, 100.0]]],
           "pic": {"px": list(saved_drawn), "pf": list(saved_fit)}}
    here_drawn, here_fit = X._drawn_map((100, 50), (30, 60), True, True, 30, 60)
    tr = X._pixel_tracks(rec, here_drawn, here_fit)
    for x, y in ((0, 0), (100, 0), (0, 50), (100, 50), (37, 12)):
        want = X._composed(X._composed(tuple(rec["tr"][0][1]), saved_fit), (1, 0, 0, 1, x, y))
        got = X._composed(X._composed(tuple(tr[0][1]), here_fit), (1, 0, 0, 1, x, y))
        assert abs(want[4] - got[4]) < 1e-6 and abs(want[5] - got[5]) < 1e-6


def test_the_write_puts_the_same_on_the_card(tmp_path):
    sc = T.parse(scene())
    look = {"op": "look", "node": 52, "tr": [[1, [1.0, 0.0, 0.0, 1.0, 300.0, 40.0]]],
            "kf": [[1, 0]]}
    pic = tmp_path / "images" / "scene_textures" / "extra.png"
    pic.parent.mkdir(parents=True)
    Image.new("RGBA", (30, 20), (10, 200, 10, 255)).save(str(pic))
    add = {"op": "add_picture", "parent": None, "index": 99, "id": X.FIRST_ADDED_ID + 1,
           "name": "PAD_Extra", "image": "scene_textures/extra.png", "w": 30, "h": 20,
           "x": 0, "y": 0, "tr": EXTRA["tr"], "kf": EXTRA["kf"], "col": []}
    applied, notes = X.apply_scene(sc, [look, add], assets_dir=str(tmp_path))
    assert applied == 2 and notes == []
    nodes = {n.name: n for n, _s in X._tree_index(sc).values()}
    tile = nodes["Tile_2"]
    assert [X._m6_of16(m) for _f, m in tile.tracks] == [(1.0, 0.0, 0.0, 1.0, 300.0, 40.0)]
    assert tile.keyframes == [(1, 0)]
    extra = nodes["PAD_Extra"]
    assert [(f, X._m6_of16(m)) for f, m in extra.tracks] == [
        (1, (2.0, 0.0, 0.0, 2.0, 40.0, 30.0)), (6, (2.0, 0.0, 0.0, 2.0, 60.0, 30.0))]
    assert extra.keyframes == [(1, 1), (8, 0)]
    # and the preview the same
    man, notes = X.apply_manifest(_man(), [look, add])
    assert notes == []
    parts = _parts(man)
    assert parts["Tile_2"]["tr"] == look["tr"] and parts["PAD_Extra"]["kf"] == EXTRA["kf"]


def _man():
    from pinball_decryptor.plugins.stern import scene_eval as E
    sc = T.parse(scene())
    return E.manifest(sc, {t["data_off"]: "scene_textures/pic_%d.png" % i
                           for i, t in sc.textures.items()})


def _pick(folder, rel="images/scene_textures/pic_21.png", place=True, keep=True):
    from pinball_decryptor.core import staged_changes
    src = folder / "My pick.png"
    Image.new("RGBA", (64, 32), (250, 220, 10, 255)).save(str(src))
    data = staged_changes.load(str(folder)) or {}
    data["image"] = {rel: str(src)}
    data["image_keep_size"] = [rel] if keep else []
    if place:
        data[X.PLACE_KEY] = [rel]
    staged_changes.save(str(folder), data)
    return src


def test_a_pick_placed_pixel_for_pixel_stays_so(tmp_path):
    """The Images tab's pick placed pixel for pixel came back fitted into the original's box
    (4x smaller) when the file did not say how it was placed."""
    from pinball_decryptor.core import staged_changes
    his = tmp_path / "his"
    _seed(his)
    _pick(his)
    X.save(str(his), {CARD: MOVES})
    zp = str(tmp_path / "his scenes.zip")
    S.export_all(str(his), zp, None, X.trees_of(str(his)))
    mine = tmp_path / "mine"
    _seed(mine)
    _load(mine, zp)
    data = staged_changes.load(str(mine))
    assert data.get(X.PLACE_KEY) == ["images/scene_textures/pic_21.png"]
    assert data["image_keep_size"] == ["images/scene_textures/pic_21.png"]


def test_save_edits_carries_the_picture_each_part_draws(tmp_path):
    """Save edits carries no picks, so its look carries the picture each part draws: the pick
    where there is one, never the stock picture with the pick's size."""
    his = tmp_path / "his"
    _seed(his)
    src = _pick(his, place=False, keep=False)
    X.save(str(his), {CARD: MOVES})
    zp = str(tmp_path / "his edits.zip")
    X.export_edits(str(his), zp)
    pics = [r["pic"] for r in X.read_looks(zp)[CARD]["nodes"]
            if r.get("pic") and r["pic"]["rel"] == "scene_textures/pic_21.png"]
    assert pics and all(p.get("picked") for p in pics)
    with zipfile.ZipFile(zp) as z:
        assert z.read(pics[0]["file"]) == src.read_bytes()


def test_a_part_the_saved_scene_lacks_is_hidden(tmp_path):
    """PAD-2237 review: the other way round. A scene saved from the stock card's project and
    loaded on a project of a card built with a part of its own (Heisei's title) kept that part
    on show, so it did not look as saved: the part is hidden, and the load says so."""
    stock = tmp_path / "stock"
    _seed(stock)
    X.save(str(stock), {CARD: MOVES})
    zp = str(tmp_path / "stock scenes.zip")
    S.export_all(str(stock), zp, None, X.trees_of(str(stock)))
    his = tmp_path / "his"
    _his_card(his)
    plans = _load(his, zp)
    assert plans[CARD]["hidden"] == ["PAD_Extra"]
    assert plans[CARD]["added"] == []
    want, got = _parts(_shown(stock)), _parts(_shown(his))
    assert X._look_hides(got["PAD_Extra"])
    for name, rec in want.items():
        assert X._same_tracks(got[name]["tr"], rec["tr"]), name
        assert got[name]["kf"] == rec["kf"], name
    hide = [op for op in X.load(str(his))[CARD]
            if op["op"] == "look" and op["node"] == EXTRA["id"]]
    assert X.describe(hide[0]) == "hidden: the saved scene does not have it"
    report = S.write_load_report(str(his), zp, {"scenes": [
        {"label": "s", "card": CARD, "ops": 3, "status": "loaded", "look": plans[CARD]}]})
    text = open(report, encoding="utf-8").read()
    assert "1 hidden" in text and "hidden, as the saved scene does not have it: PAD_Extra" in text
    # the Write hides a part on the card the same way (a hide of the test scene's Tile_2)
    sc = T.parse(scene())
    tile = {n.name: n for n, _s in X._tree_index(sc).values()}["Tile_2"]
    applied, notes = X.apply_scene(sc, [dict(hide[0], node=tile.id)])
    assert applied == 1 and notes == []
    assert tile.keyframes == [(1, 0)]


def test_a_part_hidden_already_or_my_own_is_left_alone(tmp_path):
    """Only a part the saved scene lacks that is on show here is hidden: one hidden already,
    or one of my own adds (my edits draw it), gets no edit."""
    stock = tmp_path / "stock"
    _seed(stock)
    X.save(str(stock), {CARD: MOVES})
    zp = str(tmp_path / "stock scenes.zip")
    S.export_all(str(stock), zp, None, X.trees_of(str(stock)))
    his = tmp_path / "his"
    _his_card(his)
    path = his / "images" / "scene_textures" / "scene_tree.json"
    trees = json.loads(path.read_text(encoding="utf-8"))
    for n in trees[CARD]["root"]["kids"]:
        if n["id"] == EXTRA["id"]:
            n["kf"] = [[1, 0]]
    path.write_text(json.dumps(trees), encoding="utf-8")
    plans = _load(his, zp)
    assert not (plans.get(CARD) or {}).get("hidden")
