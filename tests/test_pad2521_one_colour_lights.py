"""PAD-2521 (Ben): a light of one color has on / off on the Blocks page, no color to pick and no warning for picking one.

The page itself is worked by scripts/shot_pad2521.py --prefix after.
"""
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP


def test_the_profile_names_the_lights_of_one_color():
    p = MP.profile_for_card("godzilla_le", "1.16")
    assert {"MASER", "POWERLINE CENTER", "LOWER PLAYFIELD GI-WHT(X9)"} <= set(p.one_colour) < set(p.inserts)
    assert not {"LEFT RAMP", "BIG LOOP"} & set(p.one_colour)


def test_a_name_with_one_color_light_among_its_lines_keeps_the_color():
    sites, data, values = MP.LAMP_NEEDS
    port = {"site": {n: 1 for n in sites}, "data": {n: 1 for n in data}, "value": {n: 1 for n in values},
            "lamp": [("WHITE", (4, 0, 0), 0), ("RGB", (1, 2, 3), 0), ("BOTH", (5,), 0), ("BOTH", (6, 7, 8), 0)]}
    assert MP._one_colour(port) == ("WHITE",)


def test_a_one_color_shot_lit_in_a_color_gets_no_note():
    lit = {"op": "light_shot", "shot": "Powerline center", "color": "#ffd000", "pattern": "blink"}
    prog = {"name": "X", "seconds": 30, "scripts": [{"hat": {"kind": "mode_start"}, "do": [lit]}]}
    assert not [m for m in BM.note_marks(prog) if "Powerline" in m["text"]]


def test_on_and_off_are_the_whole_light_and_dark():
    """what the page's on / off keep: white and black, both sound programs"""
    for color in ("#ffffff", "#000000"):
        lit = {"op": "light_shot", "insert": "MASER", "color": color, "pattern": "solid"}
        prog = {"name": "X", "seconds": 30, "scripts": [{"hat": {"kind": "mode_start"}, "do": [lit]}]}
        assert not [t for t in BM.problems(prog) if "light" in t.lower()]
        assert "0x%s" % color[1:] in BM.to_c(prog, "x")
