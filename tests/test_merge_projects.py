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
        _active_folder = lambda self: a
        _cmp_reload = lambda self, folder, lines: None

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
    assert w.compare_undo_merge() and w.st["compare"]["undo"] == ""
    assert len(w.st["compare"]["result"]["parts"]["pictures"]["rows"]) == 1
    assert {p: v[0] for p, v in _stamp(a).items()} == {p: v[0] for p, v in was.items()}
