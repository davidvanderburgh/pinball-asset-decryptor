"""Simon (2026-12-05): three levels of what a Write puts on the card for PAD - Minimum / Standard / Full.

"Standard - able to extract the card and reform but not project kind of stuff - however this would include the
ability to change themes properly. Ability to add modes, edit them and so on." and "I do NOT want to give end users
access to unedited files, graphic assets, videos and audio that are stored on the modder's system." The settings
bundle (core/project_bundle.assemble_settings) carries the features' settings and the mode folders only; an Extract
of the card puts them back over the card's own files (restore_settings), themes taken back out of the card
(plugins/stern/theme_readback.py).
"""
import json
import os

from pinball_decryptor.core import project_bundle as PB
from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import theme_readback as TR


def _project(tmp_path, side, files=()):
    p = tmp_path / "proj"
    p.mkdir()
    (p / ".staged_changes.json").write_text(json.dumps(side), encoding="utf-8")
    for rel, data in files:
        f = p.joinpath(*rel.split("/"))
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return p


def test_only_the_features_go_and_nothing_from_outside_the_project(tmp_path):
    outside = tmp_path / "my pictures" / "theme pic.png"
    outside.parent.mkdir()
    outside.write_bytes(b"\x89PNG not really")
    side = {
        "handicap": {"on": True},
        "coop_play": {"on": True, "characters": {"list": [{"name": "A", "picture": str(outside)}]}},
        "scene_variants": {"names": ["Std", "Dark"], "on": True,
                           "images": {"2": {"images/scene_textures/x.png": str(outside)}}, "keep": {"2": []}},
        "image": {"images/a.png": str(outside)},                    # a pick: in the card's own files already
        "image_color_slots": {"images/a.png": 2},                   # a profile: in the card's pixels already
        "extras": {"enabled": True, "key": "secret"},               # remote access: never
        "online_coop": {"on": True, "url": "https://example.invalid", "key": "k"},
    }
    p = _project(tmp_path, side, files=[("cab_rec/show1.bin", b"rec"), ("modes/m1/mode.json", b'{"name": "M1"}'), ("audio/idx0001.wav", b"x")])
    out = tmp_path / "bundle"
    man = PB.assemble_settings(str(p), str(out))
    assert man["kind"] == "settings" and man["outside"] == [] and man["undo"] is None
    rels = sorted(e["rel"] for e in man["files"])
    assert rels == [".staged_changes.json", "cab_rec/show1.bin"]     # modes come back from the card itself
    piece = next(e["piece"] for e in man["files"] if e["rel"] == ".staged_changes.json")
    got = json.loads((out / piece).read_text(encoding="utf-8"))
    assert sorted(got) == ["coop_play", "handicap", "online_coop", "scene_variants"]
    assert got["scene_variants"] == {"names": ["Std", "Dark"], "on": True, "keep": {"2": []}}   # no picks
    assert got["coop_play"]["characters"]["list"][0]["picture"] == "@missing"
    assert got["online_coop"] == {"on": True}
    blob = b"".join(f.read_bytes() for f in out.iterdir())
    assert b"my pictures" not in blob and b"secret" not in blob and b"PNG not really" not in blob


def test_the_settings_go_back_over_the_cards_own_extract(tmp_path):
    src = _project(tmp_path, {"handicap": {"on": True}, "service_menu": {"on": ["boot_show"]},
                              "sound_modes": {"names": ["Std", "Rock"], "levels": {"2": 3}}},
                   files=[("cab_rec/show1.bin", b"rec")])
    out = tmp_path / "bundle"
    PB.assemble_settings(str(src), str(out))
    dst = tmp_path / "extracted"
    dst.mkdir()
    # the Extract of the card read the music modes' files back itself
    (dst / ".staged_changes.json").write_text(json.dumps(
        {"sound_modes": {"slots": {"idx0001": {"2": "Music mode files/x.wav"}}}, "video_variants": {"v": 1}}),
        encoding="utf-8")
    assert PB.restore_settings(str(out), str(dst)) == 2
    side = staged_changes.load(str(dst))
    assert side["handicap"] == {"on": True} and side["service_menu"] == {"on": ["boot_show"]}
    # music modes and random clips are what the Extract read off the card itself: untouched
    assert side["sound_modes"] == {"slots": {"idx0001": {"2": "Music mode files/x.wav"}}}
    assert side["video_variants"] == {"v": 1}
    assert (dst / "cab_rec" / "show1.bin").read_bytes() == b"rec"


def test_a_card_cannot_slip_in_a_setting_a_bundle_never_carries(tmp_path):
    out = tmp_path / "bundle"
    out.mkdir()
    side = json.dumps({"handicap": {"on": True}, "extras": {"enabled": True}}).encode("utf-8")
    import hashlib
    h = hashlib.sha256(side).hexdigest()
    (out / h).write_bytes(side)
    (out / PB.MANIFEST).write_text(json.dumps({"format": 1, "kind": "settings", "files": [
        {"rel": ".staged_changes.json", "piece": h, "size": len(side)}], "outside": []}), encoding="utf-8")
    dst = tmp_path / "x"
    dst.mkdir()
    PB.restore_settings(str(out), str(dst))
    assert "extras" not in staged_changes.load(str(dst))


def test_the_themes_table_and_the_pictures_a_theme_changes():
    cfg = "# image sets\ngot\tfopen64\t0x1\nsetting\t0x2\t3\nscene\tabc/scene.radium\t2\tscn_abc_2.radium\nforce\t2\n"
    assert TR.read_cfg(cfg) == [("abc/scene.radium", 2, "scn_abc_2.radium")]
    import struct
    head = struct.pack("<6I", 4, 4, 0, 4, 4, 5) + b"\x00" * 8 + struct.pack("<I", 16)
    base = b"xx" + head + b"A" * 16 + b"yy" + head + b"B" * 16
    variant = b"xx" + head + b"A" * 16 + b"yy" + head + b"C" * 16
    got = TR.changed_pictures(base, variant)
    assert len(got) == 1 and got[0][1] == b"C" * 16


def test_a_restored_path_with_backslashes_keeps_the_settings_readable(tmp_path):
    """Found on the first round trip: the settings came back as a ".card" file, so a Windows path put back into them
    was not JSON-escaped and the Extract stopped ("Invalid \escape")."""
    src = _project(tmp_path, {"attract_items": {"items": []}, "handicap": {"on": True},
                              "editions": {"names": [str(tmp_path / "proj" / "x" / "y.png")]}})
    out = tmp_path / "bundle"
    PB.assemble_settings(str(src), str(out))
    dst = tmp_path / "extracted"
    dst.mkdir()
    PB.restore_settings(str(out), str(dst))
    side = staged_changes.load(str(dst))
    assert side["editions"]["names"][0] == os.path.join(str(dst), "x", "y.png")
