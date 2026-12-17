"""PAD-2159: the Text tab on a Godot game's recovered project
(plugins/stern/godot_text): Barrels of Fun and Spooky's Looney Tunes."""

import json
import os

import pytest

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.stern import godot_text as T
from pinball_decryptor.plugins.stern import spike3_godot_project as GP

SCENE = '''[gd_scene load_steps=2 format=3]

[node name="Attract" type="Control"]

[node name="Title" type="Label" parent="."]
text = "PRESS START"

[node name="Score" type="Label" parent="."]
text = "12,345,678,900"

[node name="Filler" type="Label" parent="."]
text = "WWWWWWWWWW"

[node name="Quote" type="Label" parent="."]
text = "SAY \\"HI\\""
'''

SCRIPT = '''extends Node

const bool_text = { true: "ON" , false: "OFF" }

func _ready():
	$Title.set_text("SHOOT THE RAMP")
	$Info.text = "BONUS: %s" % bonus
	var _title = "SUPER JACKPOT"
	update_instructions("HIT THE TARGETS\\nTO LIGHT LOCK")
	Logger.debug_print("SHOULD NOT SHOW")
	if mode == "BOOL":
		Game.emit_signal("looping_fsv", "REMOVE")
	board.send("DL:%s,%s\\r" % [a, b])
	var key = "evt_%s" % name
	# $Title.text = "A COMMENT"
	$Title.text = "TOP" + str(" SCORE")
'''


@pytest.fixture
def project(tmp_path):
    proj = tmp_path / GP.PROJECT_DIR
    (proj / GP.META_DIR).mkdir(parents=True)
    (proj / GP.META_DIR / GP.META_FILE).write_text(
        json.dumps({"pack": "game.x86_64", "engine": "4.4.1"}))
    (proj / "scenes").mkdir()
    (proj / "scenes" / "attract.tscn").write_text(SCENE, newline="")
    (proj / "modes").mkdir()
    (proj / "modes" / "ramp.gd").write_text(SCRIPT, newline="")
    return tmp_path


def _rows(assets):
    return {(r["path"].rsplit("/", 1)[-1], r["original"]) for r in T.scan(str(assets))}


def test_scan_offers_scene_labels_and_shown_script_text(project):
    rows = _rows(project)
    assert rows == {
        ("attract.tscn", "PRESS START"), ("attract.tscn", 'SAY "HI"'),
        ("ramp.gd", "SHOOT THE RAMP"), ("ramp.gd", "BONUS: %s"),
        ("ramp.gd", "SUPER JACKPOT"),
        ("ramp.gd", "HIT THE TARGETS\\nTO LIGHT LOCK"),
        ("ramp.gd", " SCORE"), ("ramp.gd", "TOP"),
        # a table named for text: the settings screen shows these
        ("ramp.gd", "ON"), ("ramp.gd", "OFF"),
    }


def test_rows_may_grow(project):
    for r in T.scan(str(project)):
        assert r["grow"] and r["budget"] >= T.BUDGET


def test_extract_then_overlay_patches_a_copy_only(project):
    assets = str(project)
    assert T.extract_text(assets) == 10
    rows = text_manifest.load(assets)
    want = {"PRESS START": 'PRESS "START" NOW', "BONUS: %s": "EXTRA: %s",
            "SUPER JACKPOT": "MEGA JACKPOT",
            "SHOOT THE RAMP": "LOSES %d CODE %s"}
    for r in rows:
        if r["original"] in want:
            r["replacement"] = want[r["original"]]
    text_manifest.save(assets, rows)
    todo = GP.changed(assets, {})                 # no baseline: all files
    (proj, _eng, items) = todo["game.x86_64"]
    by = dict(items)
    scene = open(by["scenes/attract.tscn"], encoding="utf-8").read()
    script = open(by["modes/ramp.gd"], encoding="utf-8").read()
    assert 'text = "PRESS \\"START\\" NOW"' in scene
    assert '"EXTRA: %s" % bonus' in script
    assert 'var _title = "MEGA JACKPOT"' in script
    # a script line that lost its %-codes is refused, the rest go in
    assert '$Title.set_text("SHOOT THE RAMP")' in script
    # the project keeps what Extract recovered
    assert "PRESS START" in (project / GP.PROJECT_DIR / "scenes" /
                             "attract.tscn").read_text()
    assert not by["scenes/attract.tscn"].startswith(proj)


def test_overlay_adds_an_unchanged_file_only_when_text_edits_it(project):
    assets = str(project)
    T.extract_text(assets)
    base = {}
    from pinball_decryptor.plugins.stern.engine import _scan_md5
    for root, _d, files in os.walk(project / GP.PROJECT_DIR):
        for fn in files:
            p = os.path.join(root, fn)
            base[os.path.relpath(p, assets).replace(os.sep, "/")] = \
                _scan_md5(assets, p)
    assert GP.changed(assets, base) == {}
    rows = text_manifest.load(assets)
    for r in rows:
        if r["original"] == "PRESS START":
            r["replacement"] = "PUSH START"
    text_manifest.save(assets, rows)
    (_proj, _eng, items), = GP.changed(assets, base).values()
    assert [rel for rel, _p in items] == ["scenes/attract.tscn"]


def test_bof_and_spooky_offer_the_text_tab():
    from pinball_decryptor.plugins.bof.manufacturer import BOFManufacturer
    from pinball_decryptor.plugins.spooky.manufacturer import \
        SpookyManufacturer
    for m in (BOFManufacturer(), SpookyManufacturer()):
        assert m.capabilities.replace_text and m.text_can_grow
        assert "Godot project" in m.text_empty_hint


def test_ensure_manifest_reads_an_older_extract(project):
    assets = str(project)
    assert not os.path.exists(text_manifest.manifest_path(assets))
    assert T.ensure_manifest(assets)
    assert len(text_manifest.load(assets)) == 10
