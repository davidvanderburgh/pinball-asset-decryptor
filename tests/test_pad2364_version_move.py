"""PAD-2364: a project moves to a newer version of the game on the makers whose extract is a plain folder of
files: each edit lands on the same asset, and what has no place in the new version is named."""
import os

import pytest

from pinball_decryptor.core import checksums, mod_transfer, staged_changes, text_manifest, version_pairing
from pinball_decryptor.core.registry import get_manufacturer, load_plugins


def _put(root, rel, data=b"x"):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _get(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def _extract(root, files, late=None, text=None):
    for rel, data in files.items():
        _put(root, rel, data)
    checksums.generate_checksums(root)
    for rel, data in (late or {}).items():              # what a maker's Extract makes after its baseline
        _put(root, rel, data)
    if text:
        text_manifest.save(root, [{"path": p, "original": o, "replacement": ""} for p, o in text])


def _layout(key, folder):
    load_plugins()
    plugin = get_manufacturer(key)
    return plugin.version_layout(folder)


def _move(src, tgt, layout, **kw):
    plan = mod_transfer.plan_transfer(src, tgt, layout=layout, **kw)
    res = mod_transfer.apply_transfer(src, tgt, plan, layout=layout)
    return plan, res, staged_changes.load(tgt)


def _said(plan):
    return "\n".join(t for _lv, t in mod_transfer.plan_detail_lines(plan))


@pytest.fixture
def two(tmp_path):
    return str(tmp_path / "old"), str(tmp_path / "new")


def test_named_files_go_by_name_and_a_changed_original_is_said(two):
    src, tgt = two
    _extract(src, {"game/snd/a.ogg": b"A", "game/snd/b.ogg": b"B", "game/snd/c.ogg": b"C", "game/old/d.ogg": b"D"})
    _extract(tgt, {"game/snd/a.ogg": b"A", "game/snd/b.ogg": b"B new", "game/fx/d.ogg": b"D"})
    staged_changes.save(src, {"audio": {"game/snd/%s.ogg" % n: "C:/r/%s.ogg" % n for n in "abc"}
                              | {"game/old/d.ogg": "C:/r/d.ogg"}})
    plan, res, got = _move(src, tgt, _layout("jjp", src))
    assert got["audio"] == {"game/snd/a.ogg": "C:/r/a.ogg", "game/snd/b.ogg": "C:/r/b.ogg",
                            "game/fx/d.ogg": "C:/r/d.ogg"}
    said = _said(plan)
    assert "game/snd/c.ogg: that file is not in the new version" in said
    assert "changed the original too" in said and "game/snd/b.ogg" in said
    assert "game/old/d.ogg  ->  game/fx/d.ogg" in said


def test_numbered_sounds_go_by_content_never_by_number(two):
    src, tgt = two
    _extract(src, {"data/x/x_sound_001.wav": b"ONE", "data/x/x_sound_002.wav": b"TWO", "data/x/x_sound_003.wav": b"3"})
    _extract(tgt, {"data/x/x_sound_001.wav": b"NEW", "data/x/x_sound_002.wav": b"ONE", "data/x/x_sound_003.wav": b"TWO"})
    staged_changes.save(src, {"audio": {"data/x/x_sound_00%d.wav" % i: "C:/r/%d.wav" % i for i in (1, 2, 3)}})
    plan, _res, got = _move(src, tgt, _layout("cgc", src))
    assert got["audio"] == {"data/x/x_sound_002.wav": "C:/r/1.wav", "data/x/x_sound_003.wav": "C:/r/2.wav"}
    assert plan["totals"]["flagged"] == 1 and "x_sound_003.wav" in _said(plan)


def test_a_name_behind_a_number_and_files_the_baseline_leaves_out(two):
    src, tgt = two
    _extract(src, {"ccdata/x.txt": b"x"}, {"new_audio/0001_horse.wav": b"H", "display_art/0004_gun.png": b"G"})
    _extract(tgt, {"ccdata/x.txt": b"x"}, {"new_audio/0001_bell.wav": b"B", "new_audio/0002_horse.wav": b"H",
                                           "display_art/0009_gun.png": b"G2"})
    staged_changes.save(src, {"audio": {"new_audio/0001_horse.wav": "C:/r/h.wav"},
                              "image": {"display_art/0004_gun.png": "C:/r/g.png"}})
    plan, _res, got = _move(src, tgt, _layout("cgc", src))
    assert got["audio"] == {"new_audio/0002_horse.wav": "C:/r/h.wav"}
    assert got["image"] == {"display_art/0009_gun.png": "C:/r/g.png"}
    assert not plan["files"]                            # Extract's own files are not the user's


def test_spike1_pictures_with_a_reused_number_are_listed(two):
    src, tgt = two
    _extract(src, {"images/pictures/img0001.png": b"P1", "images/pictures/img0002.png": b"P2"})
    _extract(tgt, {"images/pictures/img0001.png": b"P2", "images/pictures/img0002.png": b"other"})
    staged_changes.save(src, {"image": {"images/pictures/img0001.png": "C:/r/1.png",
                                        "images/pictures/img0002.png": "C:/r/2.png"}})
    from pinball_decryptor.plugins.stern.spike1_adjustments import CardLayout
    plan, _res, got = _move(src, tgt, CardLayout(numbered=r"(audio|images|animations)/"))
    assert got["image"] == {"images/pictures/img0001.png": "C:/r/2.png"}
    assert "img0001.png" in _said(plan)


def test_dutch_pinball_version_folder(two):
    from pinball_decryptor.plugins.dp.settings import DB_REL
    src, tgt = two
    _extract(src, {"1.01/" + DB_REL: b"db1", "1.01/snd/a.wav": b"A", "1.01/cfg/x.py": b"stock\n"},
             {"_DECODED VIDEOS/1.01/v/intro.mp4": b"V"}, [("1.01/cfg/t.txt", "HELLO")])
    _extract(tgt, {"1.10/" + DB_REL: b"db2", "1.10/snd/a.wav": b"A", "1.10/cfg/x.py": b"stock\n"},
             {"_DECODED VIDEOS/1.10/v/intro.mp4": b"V"}, [("1.10/cfg/t.txt", "HELLO")])
    _put(src, "1.01/cfg/x.py", b"mine\n")
    _put(src, "1.01/notes/me.txt", b"note")
    staged_changes.save(src, {"audio": {"1.01/snd/a.wav": "C:/r/a.wav"},
                              "video": {"_DECODED VIDEOS/1.01/v/intro.mp4": "C:/r/i.mp4"}})
    text_manifest.save(src, [{"path": "1.01/cfg/t.txt", "original": "HELLO", "replacement": "HOWDY"}])
    _plan, _res, got = _move(src, tgt, _layout("dp", src))
    assert got["audio"] == {"1.10/snd/a.wav": "C:/r/a.wav"}
    assert got["video"] == {"_DECODED VIDEOS/1.10/v/intro.mp4": "C:/r/i.mp4"}
    assert _get(tgt, "1.10/cfg/x.py") == b"mine\n"
    assert _get(tgt, "1.10/notes/me.txt") == b"note" and not os.path.exists(os.path.join(tgt, "1.01"))
    assert [(r["path"], r["replacement"]) for r in text_manifest.load(tgt)] == [("1.10/cfg/t.txt", "HOWDY")]


def test_edited_files_carry_unless_the_new_version_changed_them_too(two):
    src, tgt = two
    stock = {"cfg/a.json": b"a", "cfg/b.json": b"b", "cfg/gone.json": b"g", "game.pck": b"GDPCxxxx"}
    _extract(src, stock)
    _extract(tgt, {"cfg/a.json": b"a", "cfg/b.json": b"b new", "game.pck": b"GDPCyyyy"})
    for rel in stock:
        _put(src, rel, stock[rel] + b" edited")
    os.utime(os.path.join(src, "cfg", "a.json"), (1e9, 1e9))        # dropped in, with the date it was made
    layout = _layout("spooky", src)
    plan, res, _got = _move(src, tgt, layout)
    assert _get(tgt, "cfg/a.json") == b"a edited" and _get(tgt, "cfg/b.json") == b"b new"
    assert _get(tgt, "game.pck") == b"GDPCyyyy"
    said = _said(plan)
    assert "cfg/b.json: the new version changed this file too" in said
    assert "cfg/gone.json: that file is not in the new version" in said and "game.pck: it is a game program" in said
    assert res["edited"] == 1 and "1 edited file(s) carried" in mod_transfer.carried_words(res)
    # again, with that edit undone in the old project: it is taken back here
    _put(src, "cfg/a.json", b"a")
    _plan, res, _got = _move(src, tgt, layout)
    assert _get(tgt, "cfg/a.json") == b"a" and not res["edited"]


def test_barrels_of_fun_carries_the_copy_the_user_edited(two):
    h = "1c4a29c1874032b7a7a4d19647d0c93e"
    ed, im = "pck/_EDITABLE ASSETS/Textures/foo-1c4a29.webp", "pck/.godot/imported/foo.png-%s.ctex" % h
    src, tgt = two
    for r in two:
        _extract(r, {ed: b"web", im: b"ctex", "pck/x.gd": b"gd"})
    _put(src, ed, b"web edited")
    _put(src, im, b"ctex made by the last Write")
    plan, _res, _got = _move(src, tgt, _layout("bof", src))
    assert [e["rel"] for e in plan["edited"]["matched"]] == [ed]
    assert _get(tgt, ed) == b"web edited" and _get(tgt, im) == b"ctex"


def test_a_choice_and_a_numbered_setting_find_their_new_place():
    T = version_pairing.translate_settings
    old = [{"name": "lang", "label": "Language", "kind": "enum", "labels": ["English", "French"]},
           {"name": "AD", "label": "Balls", "min": 1, "max": 9, "default": 3}]
    new = [{"name": "lang", "label": "Language", "kind": "enum", "labels": ["English", "German", "French"]},
           {"name": "AD", "label": "Balls", "min": 1, "max": 5, "default": 3}]
    assert T(old, new, {"lang": 1, "AD": 4}) == ({"lang": 2, "AD": 4}, [])
    out, lost = T(old, new, {"AD": 8, "x": 1})
    assert out == {} and [n for n, _w in lost] == ["Balls", "x"]
    a = [{"name": "AD_1", "label": "Free Play"}, {"name": "AD_2", "label": "Volume"}]
    b = [{"name": "AD_1", "label": "New One"}, {"name": "AD_2", "label": "Free Play"}]
    out, lost = T(a, b, {"AD_1": 1, "AD_2": 5})
    assert out == {"AD_2": 1} and [n for n, _w in lost] == ["Volume"]


def test_text_on_two_files_and_a_line_that_is_gone(two):
    src, tgt = two
    _extract(src, {"g/a.py": b"a", "g/b.py": b"b"}, text=[("g/a.py", "GO"), ("g/b.py", "GO"), ("g/a.py", "BYE")])
    _extract(tgt, {"g/a.py": b"a2", "g/b.py": b"b"}, text=[("g/a.py", "GO"), ("g/b.py", "GO")])
    text_manifest.save(src, [{"path": "g/a.py", "original": "GO", "replacement": "LOS"},
                             {"path": "g/b.py", "original": "GO", "replacement": ""},
                             {"path": "g/a.py", "original": "BYE", "replacement": "CIAO"}])
    plan, _res, _got = _move(src, tgt, _layout("jjp", src))
    assert [(r["path"], r["replacement"]) for r in text_manifest.load(tgt)] == [("g/a.py", "LOS"), ("g/b.py", "")]
    assert "that line is not in the file any more" in _said(plan)


def test_per_sound_settings_and_marks_follow_the_sound(two):
    src, tgt = two
    _extract(src, {"data/x/x_sound_001.wav": b"ONE", "data/x/x_sound_002.wav": b"TWO"})
    _extract(tgt, {"data/x/x_sound_001.wav": b"NEW", "data/x/x_sound_002.wav": b"ONE"})
    staged_changes.save(src, {"audio": {"data/x/x_sound_001.wav": "C:/r/1.wav"},
                              "grow_keep_whole": ["data/x/x_sound_001.wav"]})
    _plan, _res, got = _move(src, tgt, _layout("cgc", src))
    assert got["audio"] == {"data/x/x_sound_002.wav": "C:/r/1.wav"}
    assert got["grow_keep_whole"] == ["data/x/x_sound_002.wav"]


def test_a_modded_extract_against_a_stock_one(two):
    src, tgt = two
    stock = {"s/a.wav": b"A", "s/b.wav": b"B", "cfg/x.json": b"x"}
    _extract(tgt, stock, text=[("cfg/x.json", "HI")])
    _extract(src, dict(stock, **{"s/a.wav": b"MOD", "cfg/x.json": b"y"}), text=[("cfg/x.json", "YO")])
    got = version_pairing.diff_baked(src, tgt, _layout("jjp", src))
    assert list(got["saved"]["audio"]) == ["s/a.wav"] and list(got["edited"]) == ["cfg/x.json"]
    assert got["text_rows"] == [{"path": "cfg/x.json", "original": "HI", "replacement": "YO"}]
