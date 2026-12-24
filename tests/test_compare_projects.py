"""Project > Compare projects (Simon, 2026-12-22): two extracts compared by what they show."""
import json
import os

import pytest
from PIL import Image, ImageDraw

from pinball_decryptor.core import project_compare as PC

CARD = "game/assets/lcd/auto/scenes/abc12345/scene.radium"


def _pic(color, size=(64, 32), mark=True):
    im = Image.new("RGBA", size, color)
    if mark:
        ImageDraw.Draw(im).ellipse((8, 4, 40, 28), fill=tuple(min(255, c + 90) for c in color[:3]) + (255,))
    return im


def _tree(words="HELLO", rgba=(1, 1, 1, 1), at=(10, 20), scale=1.0, order=(1, 2), tex=(64, 32)):
    def node(i, name, oid, tr):
        return {"id": i, "name": name, "comps": [[1, oid]], "kf": [[1, 1]], "tr": [[1, tr]], "col": [], "ch": []}
    kids = {1: node(1, "logo", 11, [scale, 0, 0, scale, at[0], at[1]]), 2: node(2, "line", 12, [1, 0, 0, 1, 0, 0])}
    return {CARD: {
        "root": {"frames": 10, "kids": [kids[i] for i in order]}, "fonts": {}, "stage": [1360, 768], "v": 4,
        "objects": {
            "11": {"kind": "Bitmap", "image": "scene_textures/logo.png", "w": tex[0], "h": tex[1], "tex": 13},
            "12": {"kind": "Text", "text": words, "rgba": list(rgba), "rect": [0, 0, 100, 20], "font": "F_aaaaaaaa"}}}}


@pytest.fixture
def make(tmp_path):
    def build(name, tree=None, **pics):
        root = tmp_path / name
        (root / "images" / "scene_textures").mkdir(parents=True)
        (root / "text").mkdir()
        logo = pics.pop("logo", _pic((60, 60, 60, 255)))
        logo.save(root / "images" / "scene_textures" / "logo.png")
        for rel, im in pics.items():
            im.save(root / "images" / (rel + ".png"))
        from pinball_decryptor.plugins.stern import scene_edit
        monkey_trees[os.path.normpath(str(root))] = tree or _tree()
        return str(root)
    from pinball_decryptor.plugins.stern import scene_edit
    monkey_trees = {}
    real = scene_edit.trees_of
    mp = pytest.MonkeyPatch()
    mp.setattr(scene_edit, "trees_of", lambda d: monkey_trees.get(os.path.normpath(d)) or real(d))
    yield build
    mp.undo()


def _rows(part):
    return {r["name"]: r for r in part["rows"]}


def _keys(cmp):
    return {(d["key"], d["who"]) for r in cmp.scenes["rows"] for d in r["details"]}


def _stamp(root):
    return {p: (os.path.getsize(p), os.stat(p).st_mtime_ns)
            for d, _s, fs in os.walk(root) for p in (os.path.join(d, f) for f in fs)}


def test_the_same_project_twice_has_no_differences(make):
    c = PC.Comparison(make("a", card=_pic((90, 20, 20, 255))), make("b", card=_pic((90, 20, 20, 255))))
    assert c.pictures["rows"] == [] and c.scenes["rows"] == []
    assert c.pictures["same"] == 2 and c.scenes["same"] == 1


def test_a_picture_is_judged_by_eye_not_by_its_bytes(make):
    # a picture saved again a shade off is the same; a recolour and another picture are told apart
    other = _pic((60, 60, 60, 255), mark=False)
    ImageDraw.Draw(other).polygon([(60, 2), (62, 30), (44, 30)], fill=(255, 255, 255, 255))
    c = PC.Comparison(
        make("a", card=_pic((90, 90, 90, 255)), tint=_pic((90, 90, 90, 255)), pic=_pic((60, 60, 60, 255))),
        make("b", card=_pic((92, 91, 90, 255)), tint=_pic((160, 20, 20, 255)), pic=other))
    assert {n: r["what"] for n, r in _rows(c.pictures).items()} == {"tint.png": "colors", "pic.png": "picture"}


def test_a_small_colored_part_of_a_dark_picture_is_seen():
    def desk(lamp):
        im = Image.new("RGBA", (400, 300), (40, 40, 40, 255))
        ImageDraw.Draw(im).ellipse((20, 20, 45, 45), fill=lamp)
        return im
    gray, lit = desk((190, 190, 190, 255)), desk((240, 200, 60, 255))
    assert PC.look_apart(gray, lit)[0] == "colors" and PC.look_apart(lit, lit)[0] == ""
    # gray against faintly colored all over; a card's own rounding of a color stays the same picture
    assert PC.look_apart(Image.new("RGB", (64, 64), (60, 60, 60)), Image.new("RGB", (64, 64), (64, 60, 57)))[0] == "colors"
    assert PC.look_apart(Image.new("RGB", (64, 64), (80, 160, 90)), Image.new("RGB", (64, 64), (84, 158, 90)))[0] == ""


def test_who_made_a_change_needs_the_stock_project(make):
    gray, red, blue = (_pic(c) for c in ((90, 90, 90, 255), (170, 20, 20, 255), (20, 20, 170, 255)))
    a = make("a", one=red, two=gray, three=red, four=gray)
    b = make("b", one=gray, two=blue, three=blue, four=red)
    s1 = make("s1", one=gray, two=gray, three=gray, four=gray)
    s2 = make("s2", one=gray, two=gray, three=gray, four=red)

    def who(*stock):
        return {n[:-4]: r["who"] for n, r in _rows(PC.Comparison(a, b, *stock).pictures).items()}
    assert who() == {"one": "", "two": "", "three": "", "four": ""}
    assert who(s1, s2) == {"one": "here", "two": "there", "three": "both", "four": "game"}
    # one stock only: what is like it is not that project's change; the rest stays open
    assert who(s1) == {"one": "here", "two": "", "three": "", "four": ""}


def test_a_picture_both_added_is_both_projects_change(make):
    a, b = make("a", new=_pic((170, 20, 20, 255))), make("b", new=_pic((20, 20, 170, 255)))
    s1, s2 = make("s1"), make("s2")
    assert _rows(PC.Comparison(a, b, s1, s2).pictures)["new.png"]["who"] == "both"
    assert _rows(PC.Comparison(a, b, s1).pictures)["new.png"]["who"] == ""


def test_a_picture_only_one_has(make):
    c = PC.Comparison(make("a", mine=_pic((9, 9, 200, 255))), make("b"))
    (r,) = c.pictures["rows"]
    assert (r["what"], r["b"]) == ("only_a", None)
    assert c.draw(r["id"], "a") is not None and c.draw(r["id"], "b") is None


def test_a_bigger_picture_drawn_smaller_is_the_same_size_on_screen(make):
    c = PC.Comparison(make("a", _tree(scale=1.0)),
                      make("b", _tree(scale=0.5, tex=(128, 64)), logo=_pic((60, 60, 60, 255)).resize((128, 64))))
    assert c.scenes["rows"] == []


@pytest.mark.parametrize("change, key", [
    ({"words": "BYE"}, "words"), ({"rgba": (1, 0, 0, 1)}, "color"), ({"at": (30, 20)}, "place"),
    ({"order": (2, 1)}, "order")])
def test_each_scene_difference_is_named(make, change, key):
    c = PC.Comparison(make("a"), make("b", _tree(**change)), make("s1"), make("s2"), kinds=["scenes"])
    assert c.pictures is None
    assert _keys(c) == {(key, "there")}


def test_a_size_change_says_both_sizes(make):
    c = PC.Comparison(make("a"), make("b", _tree(scale=2.0)), kinds=["scenes"])
    texts = [d["text"] for d in c.scenes["rows"][0]["details"]]
    assert "Size 64 x 32 in A; 128 x 64 in B" in texts


def test_comparing_and_the_report_write_nothing_in_a_project(make, tmp_path):
    a, b = make("a", x=_pic((200, 20, 20, 255))), make("b", _tree(words="<b>BYE</b>"), x=_pic((20, 20, 200, 255)))
    was = _stamp(a), _stamp(b)
    c = PC.Comparison(a, b, make("s1", x=_pic((9, 9, 9, 255))))
    out = str(tmp_path / "report.html")
    assert PC.write_report(c, out) == 2
    page = open(out, encoding="utf-8").read()
    assert (_stamp(a), _stamp(b)) == was
    assert page.count("data:image/jpeg") >= 2 and "&lt;b&gt;BYE" in page and "<b>BYE" not in page
    assert str(tmp_path) not in page                     # a report gets passed on: no paths of this PC
    assert PC.write_report(c, out, ids=set()) == 0


def test_edits_made_in_pad_count_and_a_stock_project_is_read_without_its_own(make, monkeypatch):
    from pinball_decryptor.plugins.stern import scene_edit
    a, b = make("a"), make("b")
    ops = [{"op": "move", "node": 1, "frames": None, "dx": 25, "dy": 0}]
    monkeypatch.setattr(scene_edit, "load", lambda d: {CARD: ops} if os.path.normpath(d) == os.path.normpath(b) else {})
    assert PC.Side(b).edits and not PC.Side(b, True).edits
    assert _keys(PC.Comparison(a, b, kinds=["scenes"])) == {("place", "")}
    assert _keys(PC.Comparison(a, b, b, b, kinds=["scenes"])) == {("place", "there")}


@pytest.mark.parametrize("case", ["none", "same", "empty", "nothing"])
def test_what_cannot_be_compared_says_why(make, tmp_path, case):
    a = make("a")
    (tmp_path / "bare").mkdir()
    other = {"none": str(tmp_path / "gone"), "same": a, "empty": str(tmp_path / "bare"), "nothing": make("b")}[case]
    with pytest.raises(PC.CompareError):
        PC.Comparison(a, other, kinds=[] if case == "nothing" else ("pictures",))


def test_another_game_is_refused(make, monkeypatch):
    a, b = make("a"), make("b")
    monkeypatch.setattr(PC, "_title", lambda f: "godzilla" if f == a else "jaws")
    with pytest.raises(PC.CompareError, match="two different games"):
        PC.check(a, b)


def test_cancel_stops_it(make):
    with pytest.raises(PC.Cancelled):
        PC.Comparison(make("a"), make("b"), cancel=lambda: True)


def test_find_stock_wants_the_same_version_off_the_makers_card(make, monkeypatch):
    dirs = {n: make(n) for n in ("mod", "old", "modded", "stock")}
    for n, ver, st in (("mod", "1.17.0", "modified"), ("old", "1.16.0", "official"),
                       ("modded", "1.17.0", "modified"), ("stock", "1.17.0", "official")):
        monkeypatch.setitem(FAKE, dirs[n], {"card_version": ver, "stock": {"status": st}})
    monkeypatch.setattr("pinball_decryptor.core.extract_source.read_extract_source", FAKE.get)
    monkeypatch.setattr(PC.MT, "_game_folder", lambda f: "godzilla_le")
    assert PC.find_stock(dirs["mod"], [dirs["old"], dirs["modded"], dirs["stock"]]) == dirs["stock"]
    assert PC.find_stock(dirs["mod"], [dirs["old"]]) == ""


FAKE = {}


def test_the_window_lists_what_the_engine_found(make):
    from pinball_decryptor.webui.shellx_compare import CompareMixin
    c = PC.Comparison(make("a", x=_pic((200, 20, 20, 255))), make("b", _tree(words="BYE"), x=_pic((20, 20, 200, 255))))
    got = json.loads(json.dumps(CompareMixin._cmp_result(c)))
    assert [r["what"] for r in got["parts"]["pictures"]["rows"]] == ["Other colors"]
    assert got["parts"]["scenes"]["rows"][0]["what"] == "1 difference" and got["stock"] is False


def _versions(make, monkeypatch, **versions):
    dirs = {n: make(n) for n in versions}
    for n, ver in versions.items():
        monkeypatch.setitem(FAKE, dirs[n], {"card_version": ver, "stock": {"status": "official" if n.startswith("ref") else "modified"}})
    monkeypatch.setattr("pinball_decryptor.core.extract_source.read_extract_source", FAKE.get)
    monkeypatch.setattr(PC.MT, "_game_folder", lambda f: "godzilla_le")
    return dirs


def test_a_reference_is_warned_of_never_refused(make, monkeypatch):
    d = _versions(make, monkeypatch, a="1.16.0", b="1.17.0", ref16="1.16.0", ref17="1.17.0")
    assert PC.reference_note(d["ref16"], d["a"], d["b"], "A") == ""
    assert PC.reference_note("", d["a"], d["b"], "B") == ""
    assert "1.16.0, but project (B) is 1.17.0" in PC.reference_note(d["ref16"], d["a"], d["b"], "B")
    assert "project (A) itself" in PC.reference_note(d["a"], d["a"], d["b"], "A")
    assert PC.Comparison(d["a"], d["b"], d["ref17"], d["ref16"]).pictures is not None


def test_reference_b_is_filled_in_only_for_another_version(make, monkeypatch):
    from pinball_decryptor.webui import shellx_compare as SC
    d = _versions(make, monkeypatch, a="1.16.0", same="1.16.0", newer="1.17.0", ref16="1.16.0", ref17="1.17.0")
    monkeypatch.setattr(SC, "off_loop", lambda _ctx, f: f())

    class Win(SC.CompareMixin):
        ctx = app = None
        saved = {}

        def __init__(self):
            self.st = {"compare": {"here": d["a"], "there": d["same"], "stock_here": "", "stock_there": "", "result": None}}

        def get(self, k):
            return self.st[k]

        def set(self, **kw):
            self.st.update(kw)

        def _settings(self):
            return self.saved

        def _cmp_folders(self):
            return list(d.values())
    w = Win()
    w._cmp_stock(("here", "there"))
    st = w.st["compare"]
    assert (st["stock_here"], st["stock_there"], st["one"]) == (d["ref16"], "", True)
    w.compare_set("stock_there", d["ref17"])             # a special use: taken, warned of, not kept for later
    st = w.st["compare"]
    assert st["stock_there"] == d["ref17"] and st["note_there"] and st["version_stock_there"] == "1.17.0"
    w._cmp_keep(st)
    assert w.saved[SC.SETTING]["stock"] == {"%s 1.16.0" % PC._title(d["a"]): d["ref16"]}
    w.compare_set("there", d["newer"])
    st = w.st["compare"]
    assert (st["stock_here"], st["stock_there"], st["note_there"]) == (d["ref16"], d["ref17"], "")


def test_scenes_are_offered_only_where_the_project_has_some(make, monkeypatch):
    """A JJP project has pictures and no scene list: "No differences" in its scenes would not be true."""
    from pinball_decryptor.plugins.stern import scene_edit
    from pinball_decryptor.webui import shellx_compare as SC
    a = make("a")
    monkeypatch.setattr(SC, "off_loop", lambda _ctx, f: f())

    class Win(SC.CompareMixin):
        ctx = app = _cmp_undo = None

        def __init__(self):
            self.st = {}

        def get(self, k):
            return self.st.get(k)

        def set(self, **kw):
            self.st.update(kw)

        def _settings(self):
            return {}

        _active_folder = lambda self: a
        _cmp_folders = lambda self: []
        _cmp_stock = lambda self, sides=(): None
    kinds = {k["key"]: k for k in Win().compare_open()["kinds"]}
    assert all(kinds[k]["ready"] and not kinds[k]["why"] for k in kinds)
    monkeypatch.setattr(scene_edit, "trees_of", lambda _d: {})
    kinds = {k["key"]: k for k in Win().compare_open()["kinds"]}
    assert all(kinds[k]["ready"] and not kinds[k]["why"] for k in ("pictures", "text", "video", "audio"))
    assert not kinds["scenes"]["ready"] and kinds["themes"]["why"] == SC.NO_SCENES
    assert not kinds["service"]["ready"] and kinds["modes"]["why"] == SC.NO_MENU
