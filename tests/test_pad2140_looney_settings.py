"""PAD-2140: Looney Tunes (Spooky, Godot 4.1) default settings and high
scores, from the GDScript source in its game binary's PCK."""
import hashlib
import os
import struct
import sys
import tarfile
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.bof import gd_text as T
from pinball_decryptor.plugins.bof import pck_directory
from pinball_decryptor.plugins.bof import settings as BOF
from pinball_decryptor.plugins.spooky import settings as SP

SETTINGS_GD = '''extends AutoloadBase

var standard := {}
var pricing := {}
var feature := {}
# init sets the default settings ("quotes" and {braces} in a comment)
func _init():
	super._init("settings")
	standard["balls_per_game"] = {
		"type": "INT",
		"min_value": 1,
		"max_value": 10,
		"increments": 1,
		"current": 3,
		"display_string": "BALLS PER GAME",
		"default": 3}
	pricing["free_play"] = {"type": "BOOL", "current": true, \\
		"display_string": "FREE PLAY", "default": true}
	standard["tilt_offset"] = {"type": "INT", "min_value": -5, "max_value": 5,
		"increments": 1, "current": -2, "display_string": "TILT OFFSET", "default": -2}
	standard["volume_music"] = {"type": "FLOAT", "min_value": 0.0, "max_value": 1.0,
		"increments": 0.05, "current": 0.5, "display_string": "VOLUME: MUSIC", "default": 0.5}
	feature["toon_select"] = {
		"type": "STRING",
		"options": ["RANDOM", 'OPTIONAL SELECT', "ALWAYS SELECT"],
		"current": 0,
		"display_string": "EPISODE SELECT METHOD",
		"default": 0}
	feature["spot"] = {"type": "INT", "at": Vector2(1, 2), "min_value": 0,
		"max_value": 5, "increments": 1, "current": 1, "default": 1}
	feature["spot"]["current"] = 2

func get_value(_setting):
	return standard[_setting]["current"]
'''

DATA_GD = '''extends AutoloadBase
var classic_scores := {}
func load_default_classic():
	classic_scores["grand_champ"] = {
		"title": "GRAND CHAMP",
		"inits": "BUGS",
		"score": 5000000}
	classic_scores["high_score1"] = {
		"title": "HIGH SCORE 1",
		"inits": "DAFFY",
		"score": 4000000}
'''


def _pck_binary(files, base=104):
    body, blob, ofs = bytearray(), bytearray(), 0
    for path, data in files:
        praw = path + b"\0" * (((len(path) + 3) // 4 * 4) - len(path))
        body += struct.pack("<I", len(praw)) + praw
        body += struct.pack("<QQ", ofs, len(data)) + hashlib.md5(data).digest()
        body += struct.pack("<I", 0)
        blob += data
        ofs += len(data)
    hdr = bytearray(104)
    hdr[0:4] = b"GDPC"
    struct.pack_into("<I", hdr, 4, 3)
    struct.pack_into("<III", hdr, 8, 4, 1, 0)
    struct.pack_into("<I", hdr, 20, 2)
    struct.pack_into("<Q", hdr, 24, base)
    struct.pack_into("<Q", hdr, 32, base + ofs)
    pck = bytes(hdr) + bytes(blob) + struct.pack("<I", len(files)) + bytes(body)
    return b"\x7fELF" + b"\0" * 60 + pck + struct.pack("<Q", len(pck)) + b"GDPC"


def _looney_binary():
    return _pck_binary([(b"res://icon.svg", b"<svg/>"),
                        (b"res://autoloads/settings.gd", SETTINGS_GD.encode()),
                        (b"res://autoloads/data.gd", DATA_GD.encode())])


@pytest.fixture
def looney(tmp_path):
    proj = tmp_path / "looney"
    proj.mkdir()
    (proj / "main.x86_64").write_bytes(_looney_binary())
    (proj / "version.txt").write_text("2025_10_08")
    return proj


def _fields(text):
    g = T.GdText(text)
    return g, {(t, k): (f, s) for t, k, f, s in T.dict_assignments(g)}


# -- the source reader -------------------------------------------------------
def test_source_dictionaries_read():
    _g, d = _fields(SETTINGS_GD)
    f, spots = d[("standard", "balls_per_game")]
    assert f["current"] == 3 and f["min_value"] == 1 and f["type"] == "INT"
    assert d[("pricing", "free_play")][0]["current"] is True     # a "\" line
    assert d[("standard", "tilt_offset")][0]["min_value"] == -5
    assert d[("standard", "volume_music")][0]["increments"] == 0.05
    assert d[("feature", "toon_select")][0]["options"] == [
        "RANDOM", "OPTIONAL SELECT", "ALWAYS SELECT"]
    spot = d[("feature", "spot")]
    assert "at" not in spot[0] and spot[0]["current"] == 1     # Vector2 skipped
    assert set(spots) >= {"current", "default", "min_value"}


def test_attr_assignments_both_spellings():
    g = T.GdText(SETTINGS_GD + '\tstandard.balls_per_game.default = 4\n')
    got = {(t, k, f): v for t, k, f, v, _s in T.attr_assignments(g)}
    assert got[("feature", "spot", "current")] == 2
    assert got[("standard", "balls_per_game", "default")] == 4
    assert not any(k[0] == "_setting" for k in got)


def test_source_bake_changes_only_the_literals():
    g, d = _fields(SETTINGS_GD)
    T.set_value(g, d[("standard", "balls_per_game")][1]["current"], 5)
    T.set_value(g, d[("standard", "tilt_offset")][1]["current"], -4)
    T.set_value(g, d[("standard", "tilt_offset")][1]["default"], 1)
    T.set_value(g, d[("pricing", "free_play")][1]["current"], False)
    T.set_value(g, d[("standard", "volume_music")][1]["current"], 0.2)
    T.set_value(g, d[("feature", "toon_select")][1]["display_string"], 'SAY "HI"')
    new = g.to_bytes().decode()
    _g2, d2 = _fields(new)
    assert d2[("standard", "balls_per_game")][0]["current"] == 5
    assert d2[("standard", "tilt_offset")][0]["current"] == -4
    assert d2[("standard", "tilt_offset")][0]["default"] == 1
    assert d2[("pricing", "free_play")][0]["current"] is False
    assert d2[("standard", "volume_music")][0]["current"] == 0.2
    assert d2[("feature", "toon_select")][0]["display_string"] == 'SAY "HI"'
    old_lines, new_lines = SETTINGS_GD.splitlines(), new.splitlines()
    assert len(old_lines) == len(new_lines)
    assert sum(a != b for a, b in zip(old_lines, new_lines)) == 5


def test_literals_written_as_gdscript():
    assert [T.literal(v) for v in (True, False, 7, -3, 0.5, 2.0, "A\"B")] == [
        "true", "false", "7", "-3", "0.5", "2.0", '"A\\"B"']


# -- the game binary ---------------------------------------------------------
def test_bof_reader_takes_the_source_scripts(looney):
    scripts, _d = BOF.read_scripts(str(looney / "main.x86_64"))
    assert set(scripts) == {BOF.GAME, BOF.DATA}
    rows = {r["name"]: r for r in BOF.rows_from(scripts)}
    assert rows["standard.balls_per_game"]["default"] == 3
    assert rows["pricing.free_play"]["kind"] == "toggle"
    assert rows["feature.toon_select"]["labels"][1] == "OPTIONAL SELECT"
    assert rows["feature.spot"]["default"] == 2                 # the override
    slots = BOF.slots_from(scripts)
    assert [s["initials"] for s in slots] == ["BUGS", "DAFFY"]


def test_a_unity_player_is_refused_plainly(tmp_path):
    p = tmp_path / "main.x86_64"
    p.write_bytes(b"\x7fELF" + b"\0" * 4000)
    with pytest.raises(BOF.BofSettingsError):
        BOF.read_scripts(str(p))
    with pytest.raises(BOF.BofSettingsError):
        BOF.read(str(p))
    assert SP._looney_scripts(str(p)) is None


def test_window_reads_a_binary_inside_a_larger_file(tmp_path):
    b = _looney_binary()
    p = tmp_path / "wrapped"
    p.write_bytes(b"x" * 1536 + b + b"y" * 700)
    d = pck_directory.read(str(p), 1536, len(b))
    assert d is not None and len(d.entries) == 3
    scripts, _d = BOF.read_scripts(str(p), 1536, len(b))
    assert scripts[BOF.GAME][0] == SETTINGS_GD.encode()
    assert pck_directory.read(str(p), 1536, len(p.read_bytes())) is None


# -- Spooky: the tab ---------------------------------------------------------
def test_tab_reads_the_project_folder(looney):
    d = SP.read(str(looney))
    assert d.title == "Looney Tunes" and d.where == BOF.WHERE
    rows = {r["name"]: r for r in d.rows}
    assert rows["standard.balls_per_game"]["default"] == 3
    assert not any(k.startswith("_") for r in d.rows for k in r)
    assert [s["initials"] for s in d.slots] == ["BUGS", "DAFFY"]


def test_tab_reads_the_looney_update_in_place(looney, tmp_path):
    pkg = tmp_path / "2025.10.08.looney"
    with tarfile.open(str(pkg), "w:") as tf:
        tf.add(str(looney / "version.txt"), "version.txt")
        tf.add(str(looney / "main.x86_64"), "main.x86_64")
    d = SP.read(str(pkg))
    assert d.title == "Looney Tunes"
    assert {r["name"] for r in d.rows} >= {"pricing.free_play",
                                            "standard.balls_per_game"}
    assert DS.supported("spooky")


# -- Spooky: the bake --------------------------------------------------------
def test_bake_ships_scripts_and_override(looney):
    log = []
    n, files = SP.bake(str(looney),
                       {"pricing.free_play": 0, "standard.balls_per_game": 5},
                       {"classic_scores.grand_champ": {"initials": "pad"}},
                       log=lambda m, s="info": log.append(m))
    assert n == 3
    assert set(files) == {"pad_defaults/settings.gd", "pad_defaults/data.gd",
                          "override.cfg"}
    cfg = files["override.cfg"].decode()
    assert cfg.startswith("[autoload]")
    assert 'Settings="*/game/code/uptest/pad_defaults/settings.gd"' in cfg
    assert 'Data="*/game/code/uptest/pad_defaults/data.gd"' in cfg
    _g, d = _fields(files["pad_defaults/settings.gd"].decode())
    assert d[("standard", "balls_per_game")][0]["default"] == 5
    assert d[("pricing", "free_play")][0]["current"] is False
    assert b'"inits": "PAD"' in files["pad_defaults/data.gd"]
    assert "  Grand Champ: PAD" in log


def test_names_only_override_data_only(looney):
    (looney / "override.cfg").write_text(
        '[autoload]\n\nPadModes="*/game/code/uptest/pad/pad_modes.gd"\n')
    n, files = SP.bake(str(looney), {}, {"classic_scores.high_score1":
                                         {"initials": "DVB"}})
    assert n == 1 and set(files) == {"pad_defaults/data.gd", "override.cfg"}
    cfg = files["override.cfg"].decode()
    assert "PadModes=" in cfg and "Data=" in cfg and "Settings=" not in cfg


def test_nothing_changed_ships_nothing(looney):
    assert SP.bake(str(looney), {"standard.balls_per_game": 3}, {})[1] == {}
    n, files = SP.bake(str(looney), {}, {})
    assert (n, files) == (0, {})


def test_uptest_layout_keeps_its_folder(tmp_path):
    proj = tmp_path / "p"
    (proj / "uptest").mkdir(parents=True)
    (proj / "uptest" / "main.x86_64").write_bytes(_looney_binary())
    _n, files = SP.bake(str(proj), {"standard.balls_per_game": 4}, {})
    assert set(files) == {"uptest/pad_defaults/settings.gd",
                          "uptest/override.cfg"}


def test_merge_override_keeps_every_autoload():
    a = '[autoload]\n\nPadModes="*/x/pad_modes.gd"\n'
    b = '[application]\nrun/x=1\n[autoload]\nSettings="*/y.gd"\n'
    out = SP.merge_override(a, b)
    assert out == ('[autoload]\n\nPadModes="*/x/pad_modes.gd"\n'
                   'Settings="*/y.gd"\n')


# -- Spooky: the Write -------------------------------------------------------
def test_write_pipeline_packs_defaults_beside_the_modes(looney, tmp_path):
    from pinball_decryptor.plugins.spooky import pipeline
    wp = pipeline.WritePipeline.__new__(pipeline.WritePipeline)
    wp.assets_dir, wp.output_path = str(looney), str(tmp_path / "out.looney")
    wp._cancelled = threading.Event()
    logs = []
    wp.log = lambda m, *a, **k: logs.append(m)
    wp.progress = lambda *a, **k: None
    wp.default_settings = {"settings": {"standard.balls_per_game": 5},
                           "high_scores": {"classic_scores.grand_champ":
                                           {"initials": "PAD"}}}

    def rewrite(rel, data):
        return data
    rewrite.names = set()
    modes_cfg = b'[autoload]\n\nPadModes="*/game/code/uptest/pad/pad_modes.gd"\n'
    wp.pad_modes = ([("pad_modes.gd", b"extends Node\n", 0o644)], rewrite, "pad",
                    [("override.cfg", modes_cfg, 0o644)])
    wp.programs = {}                    # PAD-2125: no Godot project here
    wp._baked = wp._baked_defaults("plain_tar")
    assert "pad_defaults/settings.gd" in wp._baked
    assert wp._build_output("plain_tar")
    with tarfile.open(wp.output_path) as tf:
        names = tf.getnames()
        cfg = tf.extractfile("override.cfg").read().decode()
        st = tf.extractfile("pad_defaults/settings.gd").read()
    assert names.count("override.cfg") == 1
    assert {"main.x86_64", "pad/pad_modes.gd", "pad_defaults/data.gd"} <= set(names)
    assert "PadModes=" in cfg and "Settings=" in cfg and "Data=" in cfg
    assert b'"current": 5' in st
