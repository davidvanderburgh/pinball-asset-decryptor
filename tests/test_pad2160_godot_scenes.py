"""PAD-2160: the Scenes tab for Godot games (Barrels of Fun, Looney Tunes,
Spike 3 Pokemon) reads a recovered project's text scenes, lays them out the
way Godot does, and edits them by rewriting only the lines it changes."""

import pytest

from pinball_decryptor.core import godot_scenes as G

PROJECT = """config_version=5

[application]

config/name="Test"
run/main_scene="res://scenes/main.tscn"

[display]

window/size/viewport_width=800
window/size/viewport_height=600
"""

MAIN = """[gd_scene load_steps=3 format=3 uid="uid://abc"]

[sub_resource type="LabelSettings" id="LabelSettings_1"]
font_size = 40
font_color = Color(1, 0, 0, 1)

[node name="Main" type="Control"]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0

[node name="Back" type="ColorRect" parent="."]
offset_left = 10.0
offset_top = 20.0
offset_right = 110.0
offset_bottom = 70.0
color = Color(0, 0, 1, 1)

[node name="Score" type="Label" parent="."]
offset_left = 100.0
offset_top = 300.0
offset_right = 400.0
offset_bottom = 360.0
text = "SCORE"
label_settings = SubResource("LabelSettings_1")

[node name="Column" type="VBoxContainer" parent="."]
offset_left = 500.0
offset_top = 100.0
offset_right = 700.0
offset_bottom = 400.0
theme_override_constants/separation = 10

[node name="A" type="ColorRect" parent="Column"]
custom_minimum_size = Vector2(0, 50)
layout_mode = 2

[node name="B" type="ColorRect" parent="Column"]
custom_minimum_size = Vector2(0, 30)
layout_mode = 2

[node name="Middle" type="CenterContainer" parent="."]
offset_left = 0.0
offset_top = 500.0
offset_right = 200.0
offset_bottom = 600.0

[node name="C" type="ColorRect" parent="Middle"]
custom_minimum_size = Vector2(40, 20)
layout_mode = 2

[node name="World" type="Node2D" parent="."]
position = Vector2(200, 100)

[node name="Dot" type="Polygon2D" parent="World"]
position = Vector2(5, 5)
"""

SOUND = """[gd_scene format=3]

[node name="Sfx" type="AudioStreamPlayer"]
"""


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "godot_project"
    (p / "scenes").mkdir(parents=True)
    (p / "project.godot").write_text(PROJECT, encoding="utf-8")
    (p / "scenes" / "main.tscn").write_text(MAIN, encoding="utf-8", newline="")
    (p / "scenes" / "sfx.tscn").write_text(SOUND, encoding="utf-8", newline="")
    orig = p / ".pad" / "original" / "scenes"
    orig.mkdir(parents=True)
    (orig / "main.tscn").write_text(MAIN, encoding="utf-8", newline="")
    return str(p)


def _changed_lines(a, b):
    return [(x, y) for x, y in zip(a.splitlines(), b.splitlines()) if x != y]


def test_list_skips_sound_only_scenes_and_marks_main(project):
    rows = G.list_scenes(project)
    assert [r["rel"] for r in rows] == ["scenes/main.tscn"]
    assert rows[0]["main"] and not rows[0]["changed"]


def test_layout_reads_offsets_and_viewport(project):
    s = G.Scene(project, "scenes/main.tscn")
    assert s.viewport == (800.0, 600.0)
    assert s.by_path["Back"].box == pytest.approx((10, 20, 100, 50))
    assert s.by_path["."].box == pytest.approx((0, 0, 800, 600))


def test_box_container_stacks_its_children(project):
    s = G.Scene(project, "scenes/main.tscn")
    a, b = s.by_path["Column/A"], s.by_path["Column/B"]
    assert a.box == pytest.approx((500, 100, 200, 50))
    assert b.box == pytest.approx((500, 160, 200, 30))     # 50 + 10 apart
    assert a.why_fixed and not s.info(a)["movable"]
    with pytest.raises(G.SceneError):
        s.move("Column/A", 5, 5)
    # the box itself still moves, and its children with it
    s.move("Column", 0, 10)
    assert s.by_path["Column/B"].box == pytest.approx((500, 170, 200, 30))


def test_center_container_centres_its_child(project):
    s = G.Scene(project, "scenes/main.tscn")
    assert s.by_path["Middle/C"].box == pytest.approx((80, 540, 40, 20))


def test_move_rewrites_only_the_offset_lines(project):
    s = G.Scene(project, "scenes/main.tscn")
    new = s.move("Back", 15, -5)
    assert _changed_lines(MAIN, new) == [
        ("offset_left = 10.0", "offset_left = 25.0"),
        ("offset_top = 20.0", "offset_top = 15.0"),
        ("offset_right = 110.0", "offset_right = 125.0"),
        ("offset_bottom = 70.0", "offset_bottom = 65.0")]
    assert s.by_path["Back"].box == pytest.approx((25, 15, 100, 50))


def test_resize(project):
    s = G.Scene(project, "scenes/main.tscn")
    s.set_box("Back", 10, 20, 150, 80)
    assert s.by_path["Back"].box == pytest.approx((10, 20, 150, 80))
    with pytest.raises(G.SceneError):                      # draws nothing: no box
        s.set_box("World", 200, 100, 1, 1)


def test_node2d_move(project):
    s = G.Scene(project, "scenes/main.tscn")
    s.move("World/Dot", 10, 0)
    assert "position = Vector2(15, 5)" in s.text


def test_colour_of_label_goes_to_its_label_settings(project):
    s = G.Scene(project, "scenes/main.tscn")
    assert s.info(s.by_path["Score"])["colour"] == "#ff0000"
    new = s.set_colour("Score", "#00ff00")
    assert "font_color = Color(0, 1, 0, 1)" in new
    assert s.info(s.by_path["Score"])["colour"] == "#00ff00"
    new = s.set_colour("Back", "#ffffff", 0.5)
    assert "color = Color(1, 1, 1, 0.5)" in new


def test_visible_and_tint_lines_come_and_go(project):
    s = G.Scene(project, "scenes/main.tscn")
    s.set_visible("Back", False)
    assert "visible = false" in s.text and not s.by_path["Back"].drawn
    s.set_visible("Back", True)
    s.set_tint("Back", "#808080")
    assert "modulate = Color(" in s.text
    s.set_tint("Back", "#ffffff")
    assert s.text == MAIN


def test_save_then_changed_against_original(project):
    s = G.Scene(project, "scenes/main.tscn")
    s.move("Back", 1, 0)
    s.save()
    assert G.list_scenes(project)[0]["changed"]
    assert G.original_text(project, "scenes/main.tscn") == MAIN


def test_render_is_the_screen_size(project):
    pytest.importorskip("PIL")
    img = G.Scene(project, "scenes/main.tscn").render()
    assert img.size == (800, 600)
    assert img.getpixel((50, 40))[:3] == (0, 0, 255)


def test_godot_makers_offer_the_tab():
    from pinball_decryptor.core import registry
    registry.load_plugins()
    on = {m.key for m in registry.all_manufacturers() if m.capabilities.godot_scenes}
    # Stern's Spike 3 Pokemon gets its Godot scenes through the Stern Scenes tab
    assert on == {"bof", "spooky"}
