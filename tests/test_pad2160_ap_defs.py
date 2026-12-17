"""PAD-2160: American Pinball's apiav screens (Hot Wheels, Tank, BBQ) in the Scenes tab.

The layout numbers are the boxes the game's own apiav drew on the emulator rig for a
calibration screen (tank 26.07.27B, apiav 1.7.1), so a change that breaks one of them
breaks the preview's match with the machine.
"""
import os

import pytest

from pinball_decryptor.core import ap_defs as D

CAL = """# calibration screen
[
{"Container": {"id": "padcal", "z": 99999, "enabled": true, "width": "100%", "height": "100%"}},
{"Rectangle": {"id": "padcal.r1", "container": "padcal", "x": 100, "y": 100, "width": 200, "height": 100, "fillColor": "FF0000"}},
{"Rectangle": {"id": "padcal.r2", "container": "padcal", "halign": "center", "y": 250, "width": 200, "height": 50}},
{"Rectangle": {"id": "padcal.r3", "container": "padcal", "halign": "25%", "y": 330, "width": 400, "height": 50}},
{"Rectangle": {"id": "padcal.r4", "container": "padcal", "halign": "right", "y": 410, "width": 200, "height": 50}},
{"Rectangle": {"id": "padcal.r5", "container": "padcal", "x": "50%", "y": 490, "width": 200, "height": 50}},
{"Rectangle": {"id": "padcal.r6", "container": "padcal", "halign": "left", "valign": "bottom", "width": 300, "height": 60}},
{"Rectangle": {"id": "padcal.r7", "container": "padcal", "x": 1700, "valign": "75%", "width": 100, "height": 100}},
{"Rectangle": {"id": "padcal.r8", "container": "padcal", "x": 1400, "y": 100, "width": "25%", "height": "10%"}},
{"Rectangle": {"id": "padcal.r9", "container": "padcal", "halign": "center", "x": 100, "y": 570, "width": 100, "height": 40}},
{"Rectangle": {"id": "padcal.r10", "container": "padcal", "x": "10.0261%", "y": "60%", "width": 100, "height": 40}},
{"Container": {"id": "padcal.box", "container": "padcal", "x": 1000, "y": 700, "width": 600, "height": 300}},
{"Rectangle": {"id": ".bg", "fillColor": "404080"}},
{"Rectangle": {"id": ".c", "halign": "center", "valign": "center", "width": 100, "height": 50}},
{"Rectangle": {"id": ".pc", "x": "50%", "y": "50%", "width": 20, "height": 20}},
{"Rectangle": {"id": ".vb", "halign": "right", "valign": "75%", "width": 60, "height": 60}},
{"Style": {"id": "centred", "halign": "center", "fillColor": "00FF00"}},
{"Style": {"id": "placed", "x": 30, "y": 40, "width": 50, "height": 60, "fillColor": "0000FF"}},
{"Rectangle": {"id": "padcal.s1", "container": "padcal", "style": "centred", "y": 5, "width": 10, "height": 10}},
{"Rectangle": {"id": "padcal.s2", "container": "padcal", "style": "placed", "x": 300, "fillColor": "FF00FF"}},
{"Text": {"id": "padcal.t1", "container": "padcal", "textColor": "FF4040", "fillColor": "40FF40", "text": ""}},
// a comment in the other style, and a trailing comma
{"Text": {"id": "padcal.t2", "container": "padcal", "textColor": "FF4040", "text": ""}},
]
"""


def _project(tmp_path, extra=None):
    game = tmp_path / "tank"
    defs = game / "assets" / "defs"
    defs.mkdir(parents=True)
    (game / "assets" / "screen").mkdir()
    (defs / "screens.json").write_text('{"SCREENS": [{"main": {"width": 1920, "height": 1080}}]}\n')
    (defs / "cal.json").write_text(CAL)
    (defs / "skipped.json").write_text('[{"Container": {"id": "never_loaded"}}]\n')
    root = "JSON defs/screens.json\nJSON defs/cal.json\n" + (extra or "")
    (game / "assets" / "ROOT").write_text(root)
    return D.DefsProject(str(tmp_path), str(game))


def _boxes(p, cid="padcal"):
    out = {}
    for t in p.page_nodes(cid):
        n = next(x for x in t if isinstance(x, D.Node))
        out[n.id] = tuple(int(v) for v in n.box)
    return out


def test_parser_keeps_spans_through_comments_and_trailing_commas():
    text = '# head\n[\n{"A": {"x": 1, // c\n "s": "a#b//c",}},\n]\n'
    root = D.parse(text)
    obj = root.items[0].items[0][2]
    assert obj.plain() == {"x": 1, "s": "a#b//c"}
    v = obj.get("x")
    assert text[v.start:v.end] == "1"


def test_root_decides_which_files_load_and_in_what_order(tmp_path):
    p = _project(tmp_path)
    assert [d.rel for d in p.files] == ["tank/assets/defs/screens.json", "tank/assets/defs/cal.json"]
    assert "never_loaded" not in p.by_id
    assert p.node("padcal.box.bg").parent is p.node("padcal.box")


def test_layout_matches_the_rig(tmp_path):
    b = _boxes(_project(tmp_path))
    assert b["padcal.r1"] == (100, 100, 200, 100)
    assert b["padcal.r2"][0] == 860                       # center: (whole - size) // 2
    assert b["padcal.r3"][0] == 480                       # "25%": near edge at 25%
    assert b["padcal.r4"][0] == 1720                      # right
    assert b["padcal.r5"][0] == 960                       # x "50%"
    assert b["padcal.r6"][:2] == (0, 1020)                # left / bottom
    assert b["padcal.r7"][1] == 810                       # valign "75%"
    assert b["padcal.r8"][2:] == (480, 108)               # sizes in %
    assert b["padcal.r9"][0] == 910                       # halign beats x
    assert b["padcal.r10"][:2] == (192, 648)              # fractional % truncates
    assert b["padcal.box.bg"] == (1000, 700, 600, 300)    # no size: fills its parent
    assert b["padcal.box.c"][:2] == (1250, 825)
    assert b["padcal.box.pc"][:2] == (1300, 850)
    assert b["padcal.box.vb"][:2] == (1540, 925)


def test_own_attributes_beat_the_style(tmp_path):
    p = _project(tmp_path)
    b = _boxes(p)
    assert b["padcal.s2"] == (300, 40, 50, 60)
    assert p.colours(p.node("padcal.s2"))["fill"][1] == [255, 0, 255, 255]
    # Text: fillColor is the letters' color when given, else textColor
    assert p.colours(p.node("padcal.t1"))["text"][0] == "fillColor"
    assert p.colours(p.node("padcal.t2"))["text"][0] == "textColor"


def test_style_alignment_and_the_whole_screen_are_fixed(tmp_path):
    p = _project(tmp_path)
    assert "style" in p.fixed_reason(p.node("padcal.s1"))
    with pytest.raises(D.DefsError):
        p.set_box(p.node("padcal.s1"), 0, 0)
    assert p.fixed_reason(p.node("padcal.r2")) == ""
    # a colour change is still allowed on a fixed item
    p.set_colour(p.node("padcal.s1"), "fill", "123456")
    assert p.colours(p.node("padcal.s1"))["fill"][1] == [0x12, 0x34, 0x56, 255]


def test_moving_drops_alignment_and_keeps_the_rest_of_the_file(tmp_path):
    p = _project(tmp_path)
    p.set_box(p.node("padcal.box.c"), 1100, 750, 120, 70)
    text = open(os.path.join(p.defs, "cal.json"), encoding="utf-8").read()
    assert '{"Rectangle": {"id": ".c", "width": 120, "height": 70, "x": 100, "y": 50}},' in text
    assert "# calibration screen" in text and "// a comment" in text
    assert _boxes(p)["padcal.box.c"] == (1100, 750, 120, 70)
    # pictures keep their size; a move alone leaves width / height alone
    p.set_box(p.node("padcal.r1"), 10, 20)
    assert _boxes(p)["padcal.r1"] == (10, 20, 200, 100)


def test_colour_keeps_the_files_form():
    assert D.colour_out("FF0000", "00ff00") == "00FF00"
    assert D.colour_out("#FF000080", "00FF00") == "#00FF0080"
    assert D.colour_out([1, 2, 3], "0A0B0C") == [10, 11, 12]
    assert D.colour_out([1, 2, 3, 64], "0A0B0C") == [10, 11, 12, 64]
    assert D.colour("#FBF0D3") == [0xFB, 0xF0, 0xD3, 255]


def test_revert_puts_the_files_back(tmp_path):
    p = _project(tmp_path)
    before = open(os.path.join(p.defs, "cal.json"), encoding="utf-8").read()
    p.set_colour(p.node("padcal.r1"), "fill", "00FF00")
    p.set_box(p.node("padcal.r2"), 5, 5)
    assert p.changed() == ["tank/assets/defs/cal.json"]
    assert p.revert() == 1
    assert open(os.path.join(p.defs, "cal.json"), encoding="utf-8").read() == before
    assert p.changed() == []
