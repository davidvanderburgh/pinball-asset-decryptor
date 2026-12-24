"""Chosen differences merged from one project into another (Simon, 2026-12-22: "We want to be able
to selectively merge one file into another")."""
import os

import pytest

from pinball_decryptor.core import project_compare as PC, project_merge as PM, staged_changes
from tests.test_compare_projects import CARD, _pic, _rows, _stamp, _tree, make  # noqa: F401

GREY, RED = (90, 90, 90, 255), (160, 20, 20, 255)


def _ids(cmp, *kinds):
    return [r["id"] for part in (cmp.pictures, cmp.scenes) if part for r in part["rows"]
            if not PM.why_not(r) and r["id"][0] in (kinds or "ps")]


def test_a_picture_comes_in_and_b_is_not_touched(make):
    a, b = make("a", card=_pic(GREY), other=_pic(GREY)), make("b", card=_pic(RED), other=_pic(RED))
    was_b, cmp = _stamp(b), PC.Comparison(a, b)
    out = PM.merge(cmp, [_rows(cmp.pictures)["card.png"]["id"]])
    assert (out["pictures"], out["scenes"], out["left"]) == (1, 0, {})
    data = staged_changes.load(a)
    assert list(data["image"]) == ["images/card.png"]
    # its colours are in the picture already: a colour profile must not go on top
    assert data["image_color_slots"]["images/card.png"] is False
    assert set(_rows(out["cmp"].pictures)) == set(_rows(PC.Comparison(a, b).pictures)) == {"other.png"}
    assert _stamp(b) == was_b


def test_undo_puts_back_every_file(make):
    a, b = make("a", card=_pic(GREY)), make("b", _tree("BYE", (1, 0, 0, 1), at=(50, 60)), card=_pic(RED))
    was, cmp = _stamp(a), PC.Comparison(a, b)
    undo = PM.merge(cmp, _ids(cmp))["undo"]
    assert _stamp(a) != was and not undo.changed_since()
    undo.put_back()
    now = _stamp(a)
    assert {p: v[0] for p, v in now.items()} == {p: v[0] for p, v in was.items()}


def test_undo_leaves_what_was_done_since(make):
    a, b = make("a", card=_pic(GREY), mine=_pic(GREY)), make("b", card=_pic(RED), mine=_pic(GREY))
    cmp = PC.Comparison(a, b)
    undo = PM.merge(cmp, _ids(cmp))["undo"]
    data = staged_changes.load(a)
    data["service_menu"] = {"rows": ["image_set"]}
    data["image"]["images/mine.png"] = "C:/mine.png"
    staged_changes.save(a, data)
    assert not undo.changed_since()                      # nothing the merge put in was touched
    data["image"]["images/card.png"] = "C:/another.png"
    staged_changes.save(a, data)
    assert undo.changed_since()
    undo.put_back()
    now = staged_changes.load(a)
    assert now["image"] == {"images/mine.png": "C:/mine.png"} and now["service_menu"] == {"rows": ["image_set"]}
    assert not (now.get("image_color_slots") or {}).get("images/card.png")


def test_a_scene_looks_as_in_b(make):
    a = make("a", _tree(rgba=(1, 1, 1, 1)))
    b = make("b", _tree(rgba=(1, 0, 0, 1), at=(50, 60), scale=2.0, order=(2, 1)))
    cmp = PC.Comparison(a, b)
    assert {d["key"] for r in cmp.scenes["rows"] for d in r["details"]} >= {"place", "color"}
    out = PM.merge(cmp, _ids(cmp, "s"))
    assert out["left"] == {} and out["cmp"].scenes["rows"] == []
    assert PC.Comparison(a, b).scenes["rows"] == []


def test_a_scene_replaces_the_line_color_given_here(make):
    from pinball_decryptor.plugins.stern import text_colors
    a, b = make("a"), make("b", _tree(at=(50, 60)))
    text_colors.set_color(a, CARD, "HELLO", (255, 255, 255), (0, 0, 255))
    cmp = PC.Comparison(a, b)
    PM.merge(cmp, _ids(cmp, "s"))
    assert text_colors.load(a) == {} and PC.Comparison(a, b).scenes["rows"] == []


def test_what_does_not_fit_is_said_and_stays_listed(make):
    a, b = make("a"), make("b", _tree("GOODBYE"))
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"), fits=lambda _r, _new: False)
    assert "HELLO" in " ".join(next(iter(out["left"].values()))) and len(out["cmp"].scenes["rows"]) == 1


def test_a_cancelled_merge_leaves_nothing(make):
    a, b = make("a", card=_pic(GREY)), make("b", _tree(at=(50, 60)), card=_pic(RED))
    cmp, was = PC.Comparison(a, b), None
    was = {p: v[0] for p, v in _stamp(a).items()}
    with pytest.raises(PC.Cancelled):
        PM.merge(cmp, _ids(cmp), progress=None, cancel=iter([False] * 4 + [True] * 99).__next__)
    assert {p: v[0] for p, v in _stamp(a).items()} == was


def test_one_side_only_cannot_be_ticked(make):
    a, b = make("a", mine=_pic(GREY)), make("b", yours=_pic(RED))
    cmp = PC.Comparison(a, b)
    rows = _rows(cmp.pictures)
    assert PM.why_not(rows["mine.png"]) and PM.why_not(rows["yours.png"])
    with pytest.raises(PC.CompareError):
        PM.merge(cmp, [r["id"] for r in rows.values()])


def test_lines_with_the_same_words_and_other_colors():
    # the Text tab goes by the words: the fading line takes it, the others a colour of their own
    def line(i, rgba, col=()):
        return "%d" % i, {"kind": "Text", "text": "X", "rgba": rgba}, {"col": list(col)}
    fade = [[9, [0.5, 0.5, 0.5, 0.5], [0, 0, 0, 0]]]
    here = {1: line(1, (0.6, 0.6, 0.6, 1)), 2: line(2, (1, 1, 1, 1), fade)}
    there = {1: line(1, (0, 1, 0, 1)), 2: line(2, (0, 1, 0, 1), fade)}
    want, ops = PM._line_colors(here, there)
    assert want == {"X": ((255, 255, 255), (0, 255, 0))}
    assert [(o["op"], o["node"], o["pick"].upper().lstrip("#")) for o in ops] == [("text_colour", 1, "00FF00")]


def test_a_recolored_font_is_paired_by_the_lines_it_draws(make):
    def font(root, key, color):
        d = os.path.join(root, "images", "scene_textures", "glyphs", key)
        os.makedirs(d)
        _pic(color).save(os.path.join(d, "U+0048_H.png"))
        with open(os.path.join(root, "images", "scene_textures", "glyph_images.txt"), "w", encoding="utf-8") as f:
            f.write("\t".join(["scene_textures/glyphs/%s/U+0048_H.png" % key, "scene_textures/%s.png" % key, "0x48",
                               "0", "0", "64", "32", "F"]) + "\n")
    ta, tb = _tree(), _tree()
    ta[CARD]["objects"]["12"]["font"], tb[CARD]["objects"]["12"]["font"] = "radimg_F_8x8_aaaaaaaa", "radimg_F_8x8_bbbbbbbb"
    a, b = make("a", ta), make("b", tb)
    font(a, "radimg_F_8x8_aaaaaaaa", GREY)
    font(b, "radimg_F_8x8_bbbbbbbb", RED)
    cmp = PC.Comparison(a, b)
    fonts = [r for r in cmp.pictures["rows"] if r["what"] == "font"]
    assert len(fonts) == 1 and len(fonts[0]["letters"]) == 1
    PM.merge(cmp, [fonts[0]["id"]])
    assert not [r for r in PC.Comparison(a, b).pictures["rows"] if r["what"] == "font"]


def test_the_window_asks_merges_and_takes_it_back(make, monkeypatch):
    from pinball_decryptor.webui import shellx_compare as SC
    a, b = make("a", card=_pic(GREY)), make("b", card=_pic(RED))
    asked, told = [], []
    say = {"yes": False}
    monkeypatch.setattr(SC, "off_loop", lambda _ctx, f: f())
    monkeypatch.setattr(SC.compat.messagebox, "askyesno", lambda _t, m, **k: asked.append(m) or say["yes"])
    monkeypatch.setattr(SC.compat.messagebox, "showinfo", lambda _t, m, **k: told.append(m))
    monkeypatch.setattr(SC.compat.messagebox, "showwarning", lambda _t, m, **k: told.append(m))

    class Win(SC.CompareMixin):
        ctx = app = None

        def __init__(self):
            self._cmp = PC.Comparison(a, b)
            self.st = {"compare": {"here": a, "there": b, "undo": "", "result": None}, "job": None}

        def get(self, k):
            return self.st[k]

        def set(self, **kw):
            self.st.update(kw)

        def _settings(self):
            return {}

        _running = _flush_tabs = lambda self: None
        _active_folder = lambda self: say.get("open", a)
        _cmp_reload = lambda self, folder, lines: None
        _tm_keep = lambda self, folder: True

        def _start_job(self, _title, _line, work, done):
            done(work(lambda *a: None, lambda: False), None)
    w, was = Win(), _stamp(a)
    ids = _ids(w._cmp)
    assert not w.compare_merge(ids) and "1 picture from Project B" in asked[0]
    assert _stamp(a) == was                              # No: nothing is touched
    say["yes"] = True
    assert w.compare_merge(ids) and "Merged 1 picture" in told[0]
    st = w.st["compare"]
    assert st["undo"] == "1 picture" and st["result"]["parts"]["pictures"]["rows"] == []
    merged, n = _stamp(a), len(asked)
    say["open"] = b                                      # another project was opened meanwhile
    assert not w.compare_undo_merge() and "Another project is open" in told[-1] and a in told[-1]
    assert _stamp(a) == merged and len(asked) == n and w.st["compare"]["undo"] == "1 picture"
    del say["open"]
    assert w.compare_undo_merge() and w.st["compare"]["undo"] == ""
    assert len(w.st["compare"]["result"]["parts"]["pictures"]["rows"]) == 1
    assert {p: v[0] for p, v in _stamp(a).items()} == {p: v[0] for p, v in was.items()}


# ---- animations and themes (Simon, 2026-12-23: "I think it must carry animation frames ... Themes ... it should ask
# if we want to do the theme for that scene here too")
BLUE = (20, 20, 170, 255)


def _with_frames(tree):
    man = tree[CARD]
    man["objects"]["21"] = {"kind": "StreamingFlipbook", "name": "f", "frames": 3, "w": 64, "h": 32, "seq": [
        None] + [{"w": 64, "h": 32, "index": i, "m": [1, 0, 0, 1, 0, 0], "image": "scene_textures/f%d.png" % i}
                 for i in (1, 2)]}
    man["root"]["kids"].append({"id": 3, "name": "fire", "comps": [[1, 21]], "kf": [[1, 1]],
                                "tr": [[1, [1, 0, 0, 1, 0, 0]]], "col": [], "ch": []})
    return tree


def _frames(root, *colors):
    for i, c in enumerate(colors, 1):
        _pic(c).save(os.path.join(root, "images", "scene_textures", "f%d.png" % i))
    return root


def _scene(cmp):
    return [d for r in cmp.scenes["rows"] for d in r["details"]]


def test_animation_frames_are_compared_and_come_in(make):
    a = _frames(make("a", _with_frames(_tree())), GREY, GREY)
    b = _frames(make("b", _with_frames(_tree())), GREY, RED)
    cmp = PC.Comparison(a, b)
    assert [(d["key"], d["text"]) for d in _scene(cmp)] == [("frames", "Other pictures in 1 of its 3 animation frames")]
    out = PM.merge(cmp, _ids(cmp, "s"))
    assert out["left"] == {} and out["with_scenes"] == 1 and PC.Comparison(a, b).scenes["rows"] == []
    assert list(staged_changes.load(a)["image"]) == ["images/scene_textures/f2.png"]


def _added(root, name, color):
    d = os.path.join(root, "images", "scene_textures", "added")
    os.makedirs(d, exist_ok=True)
    _pic(color).save(os.path.join(d, name))
    return "scene_textures/added/" + name


def _animate(root, where, **anim):
    from pinball_decryptor.plugins.stern import scene_edit as SE
    one, two = _added(root, "one.png", RED), _added(root, "two.png", BLUE)
    SE.save(where, {CARD: [
        {"op": "add_picture", "parent": None, "index": 2, "id": 1000001, "name": "PAD_x", "image": one, "w": 64, "h": 32,
         "x": 5, "y": 6},
        dict({"op": "anim", "node": 1000001, "images": [{"image": two, "w": 64, "h": 32}], "every": 6}, **anim)]})


@pytest.mark.parametrize("anim", [{}, {"pulse": 0.25, "period": 36}, {"start": 3, "end": 8, "fade_in": 4}])
def test_an_animated_picture_comes_in_playing(make, anim):
    from pinball_decryptor.plugins.stern import scene_edit as SE
    a, b = make("a"), make("b")
    _animate(b, b, **anim)
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"))
    assert out["left"] == {} and PC.Comparison(a, b).scenes["rows"] == []
    ops = SE.load(a)[CARD]
    assert [im["image"] for op in ops if op["op"] == "anim" for im in op["images"]] == ["scene_textures/added/two.png"]
    again = PC.Comparison(a, b)                          # and once more changes nothing
    assert again.scenes["same"] == 1


def _theme(root, name, ops=None, pics=None, looks=None, colors=None):
    from pinball_decryptor.plugins.stern import scene_edit as SE, scene_variants as SV
    SV.set_themes_on(root, True)
    n = SV.add_set(root, name)
    where = SE.theme_dir(root, n)
    if ops:
        SE.save(where, {CARD: ops})
    if pics or colors:
        SV.load_pictures(root, n, pics or {}, colors or {})
    if looks:
        SV.put_scene_looks(root, n, looks)
    return n


GRAY_LOOK = {"name": "Black and white", "gamma": [1, 1, 1], "gain": [1, 1, 1], "lift": [0, 0, 0], "saturation": 0.0}
MOVE = {"op": "move", "node": 1, "dx": 30, "dy": 5}


def _seen(root, n):
    from pinball_decryptor.plugins.stern import scene_edit as SE
    return PC.Side(SE.theme_dir(root, n))


def test_a_scenes_theme_comes_in_when_asked(make, tmp_path):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a", _tree(rgba=(1, 0, 0, 1))), make("b", _tree(rgba=(1, 0, 0, 1), at=(50, 60)))
    own = str(tmp_path / "own.png")
    _pic(BLUE).save(own)
    _theme(b, "Night", [MOVE], {"images/scene_textures/logo.png": (own, False, None)},
           {CARD + "#2": {"on": True, "profile": GRAY_LOOK}})
    was, was_b, cmp = {p: v[0] for p, v in _stamp(a).items()}, _stamp(b), PC.Comparison(a, b)
    ids = _ids(cmp, "s")
    assert [(e["n"], e["name"], e["cards"]) for e in PM.themes_of(cmp, ids)] == [(2, "Night", [(CARD, CARD)])]
    out = PM.merge(cmp, ids)                             # not asked for: only theme 1's scene
    assert out["themes"] == [] and SV.set_names(a) == ["Standard"]
    out["undo"].put_back()
    out = PM.merge(cmp, ids, themes={2: 0})
    assert out["left"] == {} and [(t["n"], t["name"], t["left"]) for t in out["themes"]] == [(2, "Night", {})]
    assert PC.scene_apart(_seen(a, 2), CARD, _seen(b, 2), CARD) == {}
    assert PC._apart(_seen(a, 2), "scene_textures/logo.png", _seen(b, 2), "scene_textures/logo.png")[0] == ""
    assert SV.scene_looks(a, 2)[CARD + "#2"]["profile"]["saturation"] == 0.0     # still a profile, to change there
    assert not (staged_changes.load(a).get("image") or {}).get("images/scene_textures/logo.png")
    assert PC.Comparison(a, b).scenes["rows"] == []      # theme 1 is as (B)'s theme 1
    assert _stamp(b) == was_b
    out["undo"].put_back()
    assert {p: v[0] for p, v in _stamp(a).items()} == was


def test_a_themes_profile_goes_on_the_text_tabs_color(make):
    # a line that fades as well: its color came in through the Text tab, and the theme's profile goes on that
    def fading(rgba):
        t = _tree(rgba=rgba)
        t[CARD]["root"]["kids"][1]["col"] = [[1, [1, 1, 1, 1], [0, 0, 0, 0]], [5, [0.5, 0.5, 0.5, 0.5], [0, 0, 0, 0]]]
        return t
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a", fading((1, 1, 1, 1))), make("b", fading((0, 1, 0.2, 1)))
    _theme(b, "Gray", looks={CARD + "#2": {"on": True, "profile": GRAY_LOOK}})
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"), themes={2: 0})
    assert (out["left"], out["themes"][0]["left"]) == ({}, {}) and CARD + "#2" in SV.scene_looks(a, 2)


def test_a_theme_goes_into_one_that_is_there(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b", _tree(at=(50, 60)))
    for root, dx in ((a, 99), (b, 30)):
        _theme(root, "Day")
        _theme(root, "Night", [dict(MOVE, dx=dx)])
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"), themes={3: 3})
    assert [(t["n"], t["left"]) for t in out["themes"]] == [(3, {})] and SV.set_names(a) == ["Standard", "Day", "Night"]
    assert PC.scene_apart(_seen(a, 3), CARD, _seen(b, 3), CARD) == {}


def test_a_theme_that_only_colors_a_picture_colors_it_here(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a", logo=_pic(RED)), make("b", _tree(at=(50, 60)), logo=_pic(RED))
    _theme(b, "Gray", colors={"images/scene_textures/logo.png": {"color": True, "profile": GRAY_LOOK}})
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"), themes={2: 0})
    assert out["themes"][0]["left"] == {} and SV.set_pictures(a, 2) == {}      # no copy of the picture
    assert PC._apart(_seen(a, 2), "scene_textures/logo.png", _seen(b, 2), "scene_textures/logo.png")[0] == ""


def test_an_animated_picture_of_a_theme_comes_in(make):
    from pinball_decryptor.plugins.stern import scene_edit as SE
    a, b = make("a"), make("b", _tree(at=(50, 60)))
    _animate(b, SE.theme_dir(b, _theme(b, "Night")))
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "s"), themes={2: 0})
    assert out["themes"][0]["left"] == {} and CARD not in {
        c for c, ops in SE.load(a).items() if any(o["op"] == "add_picture" for o in ops)}


def test_undo_drops_the_names_the_images_tab_gave_the_merged_pictures(make):
    from pinball_decryptor.core import colour_profile as cp
    a, b = make("a", card=_pic(GREY), built=_pic(GREY)), make("b", card=_pic(RED), built=_pic(RED))
    staged_changes.save(a, {"replacement_names": {"images/built.png": "old.png"}})
    before = staged_changes.load(a) or {}
    cmp = PC.Comparison(a, b)
    out = PM.merge(cmp, _ids(cmp, "p"))
    data = staged_changes.load(a)
    assert data["image"]
    data["replacement_names"] = dict({r: "red.png" for r in data["image"]}, **{"audio/x.wav": "mine.wav"})
    staged_changes.save(a, data)
    out["undo"].put_back()
    data = staged_changes.load(a)
    assert data["replacement_names"] == {"audio/x.wav": "mine.wav", "images/built.png": "old.png"}
    assert cp.built_image_rels(a) == {"images/built.png"}
    assert {k: v for k, v in data.items() if k != "replacement_names"} == {
        k: v for k, v in before.items() if k != "replacement_names"}


# ---- whole themes (Simon, 2026-12-23: "we should have a facility to compare and merge themes too")
def _modes(root, *names):
    data = staged_changes.load(root) or {}
    data["sound_modes"] = {"names": list(names), "slots": {
        "audio/idx0001.wav": {str(m): "C:/m%d.wav" % m for m in range(2, len(names) + 1)}}}
    staged_changes.save(root, data)


def _clip(root, n, rel, blob):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    src = os.path.join(root, "%d_%s" % (n, os.path.basename(rel)))
    with open(src, "wb") as f:
        f.write(blob)
    SV.set_clip(root, n, rel, src)


def _slot(*roots):
    for root in roots:
        os.makedirs(os.path.join(root, "video"), exist_ok=True)
        with open(os.path.join(root, "video", "intro.mp4"), "wb") as f:
            f.write(b"stock")


def _look(root, n, on=True):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    data = staged_changes.load(root) or {}
    data["video_color_profiles"] = {**(data.get("video_color_profiles") or {}), SV.video_key(n): GRAY_LOOK}
    staged_changes.save(root, data)
    SV.set_video_on(root, n, on)


def _by_kind(cmp):
    return {(r["theme"], r["kind"]): r for r in cmp.themes["rows"]}


def test_a_scene_only_a_theme_shows_otherwise_has_a_row(make):
    from pinball_decryptor.plugins.stern import scene_edit as SE
    a, b = make("a"), make("b")
    _theme(a, "Night"), _theme(b, "Other"), _theme(b, "night", ops=[MOVE])
    cmp = PC.Comparison(a, b)
    assert not cmp.scenes["rows"] and not cmp.pictures["rows"]
    rows = _by_kind(cmp)
    # a theme with nothing of its own is listed too, and one is paired by its name whatever its number
    assert set(rows) == {("night", "scene"), ("Other", "whole")}
    row = rows["night", "scene"]
    assert (row["n"], row["m"]) == (3, 2) and row["details"]
    before = _stamp(a)
    out = PM.merge(cmp, [row["id"]])
    assert out["themes"][0]["left"] == {} and [r["kind"] for r in out["cmp"].themes["rows"]] == ["whole"]
    assert not SE.load(a)                                # theme 1 is as it was
    assert not PC.scene_apart(_seen(a, 2), CARD, _seen(b, 3), CARD)
    out["undo"].put_back()
    assert {p: v[0] for p, v in _stamp(a).items()} == {p: v[0] for p, v in before.items()}


def test_a_whole_theme_comes_in_as_a_new_one(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b")
    _slot(a, b), _modes(a, "Standard", "Heisei"), _modes(b, "Standard", "Showa", "Heisei")
    n = _theme(b, "Mono", ops=[MOVE])
    _clip(b, n, "video/intro.mp4", b"mono"), _look(b, n), SV.set_music(b, n, 3)
    before, was_b = _stamp(a), _stamp(b)
    cmp = PC.Comparison(a, b, kinds=("themes",))
    assert {r["kind"] for r in cmp.themes["rows"]} == {"scene", "clip", "look", "music"}
    assert not any(PM.why_not(r) for r in cmp.themes["rows"])
    out = PM.merge(cmp, [r["id"] for r in cmp.themes["rows"]])
    assert out["cmp"].themes["rows"] == [] and SV.set_names(a) == ["Standard", "Mono"]
    # the music mode goes by its name, the video is a copy in the project
    assert SV.music_of(a, 2) == 2 and SV.video_look(a, 2) is not None
    own = SV.set_clips(a, 2)["video/intro.mp4"]
    assert own.startswith(a) and open(own, "rb").read() == b"mono"
    assert _stamp(b) == was_b
    out["undo"].put_back()
    assert {p: v[0] for p, v in _stamp(a).items()} == {p: v[0] for p, v in before.items()}


def test_a_theme_goes_back_to_what_b_has(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b")
    _slot(a, b), _modes(a, "Standard", "Heisei")
    n = _theme(a, "Mono", ops=[MOVE])
    _clip(a, n, "video/intro.mp4", b"mono"), _look(a, n), SV.set_music(a, n, 2)
    _theme(b, "Mono"), _theme(a, "Mine")
    cmp = PC.Comparison(a, b, kinds=("themes",))
    alone = _by_kind(cmp)["Mine", "whole"]
    assert PM.why_not(alone).startswith("Only in A")
    out = PM.merge(cmp, [r["id"] for r in cmp.themes["rows"]])
    assert [r["theme"] for r in out["cmp"].themes["rows"]] == ["Mine"]
    assert (SV.set_clips(a, n), SV.video_look(a, n), SV.music_of(a, n)) == ({}, None, 0)


def test_theme_ones_look_and_what_a_has_no_place_for(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b")
    _slot(b), _modes(b, "Standard", "Showa"), _look(b, 1)
    n = _theme(b, "Mono")
    _clip(b, n, "video/intro.mp4", b"mono"), SV.set_music(b, n, 2)
    cmp = PC.Comparison(a, b, kinds=("themes",))
    rows = _by_kind(cmp)
    assert PM.why_not(rows["Mono", "clip"]) == "Project A has no such video."
    assert "no music mode called Showa" in PM.why_not(rows["Mono", "music"])
    out = PM.merge(cmp, [rows["Standard", "look"]["id"]])
    assert SV.video_look(a, 1) is not None and len(SV.set_names(a)) == 1 and out["themes"][0]["n"] == 1


def test_a_theme_row_can_go_into_a_theme_of_another_name(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    a, b = make("a"), make("b")
    _theme(a, "Dark"), _theme(b, "Night", ops=[MOVE])
    cmp = PC.Comparison(a, b)
    ids = [r["id"] for r in cmp.themes["rows"] if r["n"]]
    out = PM.merge(cmp, ids, themes={2: 2})
    # from then on the two are compared with each other
    assert SV.set_names(a) == ["Standard", "Dark"] and out["cmp"].themes["rows"] == []


def _font(root, key, im):
    sheets = os.path.join(root, "images", "scene_textures")
    os.makedirs(os.path.join(sheets, "glyphs", key))
    im.save(os.path.join(sheets, "glyphs", key, "U+0048_H.png"))
    im.save(os.path.join(sheets, key + ".png"))
    with open(os.path.join(sheets, "glyph_images.txt"), "w", encoding="utf-8") as f:
        f.write("\t".join(["scene_textures/glyphs/%s/U+0048_H.png" % key, "scene_textures/%s.png" % key, "0x48",
                           "0", "0", "64", "32", "F"]) + "\n")


def test_a_line_keeps_its_look_when_its_font_comes_in(make, monkeypatch):
    """(B)'s theme shows a line gray by a look of its own, over letters that stay red. (A)'s letters are gray, so the line
    looks right; with (B)'s font it needs (B)'s look too."""
    from pinball_decryptor.plugins.stern import text_colour
    ta, tb = _tree(), _tree()
    fa, fb = "radimg_F_8x8_aaaaaaaa", "radimg_F_8x8_bbbbbbbb"
    ta[CARD]["objects"]["12"].update(font=fa, styled=True), tb[CARD]["objects"]["12"].update(font=fb, styled=True)
    a, b = make("a", ta), make("b", tb)
    _font(a, fa, _pic(RED).convert("L").convert("RGBA")), _font(b, fb, _pic(RED))
    monkeypatch.setattr(text_colour, "font_pictures", lambda _d, font: ["images/scene_textures/%s.png" % font["key"]])
    monkeypatch.setattr(text_colour, "fonts_by_key", lambda d: {k: {"key": k, "name": "F"} for k in (fa, fb)
                                                                if os.path.isfile(os.path.join(d, "images", "scene_textures", k + ".png"))})
    node = next(i for i, p in PC._parts(PC.Side(b), CARD)[0].items() if p["words"])
    warm = dict(GRAY_LOOK, name="Warm", saturation=1.0, gain=[1.0, 0.8, 0.8])
    _theme(b, "Mono", colors={"images/scene_textures/%s.png" % fb: {"color": True, "profile": warm}},
           looks={"%s#%d" % (CARD, node): {"on": True, "profile": GRAY_LOOK}})
    cmp = PC.Comparison(a, b, kinds=("themes",))
    assert [r["kind"] for r in cmp.themes["rows"]] == ["font"]
    out = PM.merge(cmp, [cmp.themes["rows"][0]["id"]])
    assert out["cmp"].themes["rows"] == []


def test_a_themes_font_is_a_row_of_its_own(make):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    ta, tb = _tree(), _tree()
    fa, fb = "radimg_F_8x8_aaaaaaaa", "radimg_F_8x8_bbbbbbbb"
    ta[CARD]["objects"]["12"]["font"], tb[CARD]["objects"]["12"]["font"] = fa, fb
    a, b = make("a", ta), make("b", tb)
    _font(a, fa, _pic(RED)), _font(b, fb, _pic(RED))
    n = _theme(b, "Mono", colors={"images/scene_textures/%s.png" % fb: {"color": True, "profile": GRAY_LOOK}})
    cmp = PC.Comparison(a, b, kinds=("themes",))
    row = _by_kind(cmp)["Mono", "font"]
    assert (row["name"], row["sheets"], PM.why_not(row)) == ("Font F", ["scene_textures/%s.png" % fa], "")
    out = PM.merge(cmp, [row["id"]])
    assert out["themes"][0]["left"] == {} and not [r for r in out["cmp"].themes["rows"] if r["kind"] == "font"]
    # the font is the same file in both: only the color comes in, for the theme alone
    assert not SV.set_pictures(a, 2) and n == 2 and not staged_changes.load(a).get("image")


def test_letters_that_come_out_alike_are_the_same(make):
    """Black and white over colored letters, against a font whose letters are gray already: nothing to see."""
    red, gray = make("a"), make("b")
    grays = _pic(RED).convert("L").convert("RGBA")
    for root, im in ((red, _pic(RED)), (gray, grays)):
        im.save(os.path.join(root, "images", "scene_textures", "F.png"))
    part = lambda side, art: {"color": ([[1.0] * 4], [], [art]), "inks": [(side, "F", art)]}      # noqa: E731
    a, b, art = PC.Side(red), PC.Side(gray), {"profile": GRAY_LOOK, "mul": None}
    assert PC._same_ink(part(a, art), part(b, None))
    assert not PC._same_ink(part(a, None), part(a, art))
    assert not PC._same_ink(part(a, dict(art, mul=[0.5, 0.5, 0.5])), part(b, None))


def test_the_window_asks_where_a_ticked_theme_goes():
    from pinball_decryptor.webui import shellx_compare as SC
    from pinball_decryptor.plugins.stern import scene_variants as SV
    asked = []

    class Win(SC.CompareMixin):
        class window:
            @staticmethod
            def ask_pick(_t, message, options, value=None, ok="Load"):
                asked.append((message, [o["value"] for o in options], value))
                return value
    mp = pytest.MonkeyPatch()
    mp.setattr(SV, "set_names", lambda _f: ["Standard", "Dark", "Night"])
    found = [{"n": 2, "name": "Night", "cards": [], "ticked": 3, "into": 3}, {"n": 3, "name": "Dusk", "cards": [], "ticked": 1, "into": 0}]
    try:
        # there is no "do not bring" for what was ticked
        assert Win()._cmp_ask_themes("x", found) == {2: 3, 3: 0}
        assert [(o, v) for _m, o, v in asked] == [([2, 3, "new"], 3), ([2, "new"], "new")]
        assert asked[0][0].startswith("You ticked 3 rows of theme 2 of Project B (Night).")
    finally:
        mp.undo()


def test_the_window_asks_about_each_theme():
    from pinball_decryptor.webui import shellx_compare as SC
    from pinball_decryptor.plugins.stern import scene_variants as SV
    asked, say = [], ["no", "new", 2]

    class Win(SC.CompareMixin):
        class window:
            @staticmethod
            def ask_pick(_t, message, options, value=None, ok="Load"):
                assert ok == "Continue"
                asked.append((message, [o["value"] for o in options], value))
                return say.pop(0) if say else None
    mp = pytest.MonkeyPatch()
    mp.setattr(SV, "set_names", lambda _f: ["Standard", "Night"])
    found = [{"n": n, "name": name, "cards": [(CARD, CARD)]} for n, name in ((2, "Day"), (3, "Dusk"), (4, "night"))]
    try:
        assert Win()._cmp_ask_themes("x", found) == {3: 0, 4: 2}
        assert [(o, v) for _m, o, v in asked] == [(["no", 2, "new"], "new"), (["no", 2, "new"], "new"), (["no", 2, "new"], 2)]
        assert "Theme 2 of Project B (Day) shows 1 of the ticked scenes" in asked[0][0]
        assert Win()._cmp_ask_themes("x", found) is None  # Cancel stops the merge
    finally:
        mp.undo()
