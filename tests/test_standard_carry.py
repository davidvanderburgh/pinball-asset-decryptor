"""What a Standard card carries for PAD (Simon, 2026-12-21, after the save audit: "Standard missing settings? Which are
these?" ... "Yes, fix them").

The audit found the settings bundle (core/project_bundle.SETTINGS_CARRY) had not been told of any feature added since
5 Dec - Practice Mode, Split Flipper Battle, Offline Insider, a mode's own clips - nor of a theme's video look and its
own clips, so an Extract of a Standard card lost them. These tests pin each, and the guard test makes a setting added
later fail here until it says whether a Standard card carries it.
"""
import json
import os
import re

from pinball_decryptor.core import project_bundle as PB
from pinball_decryptor.core import project_carry as PC
from pinball_decryptor.core import staged_changes

ROOT = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor")


def _project(tmp_path, side, files=(), name="proj"):
    p = tmp_path / name
    p.mkdir()
    (p / ".staged_changes.json").write_text(json.dumps(side), encoding="utf-8")
    for rel, data in files:
        f = p.joinpath(*rel.split("/"))
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return p


def _carried(out, man):
    piece = next(e["piece"] for e in man["files"] if e["rel"] == ".staged_changes.json")
    return json.loads((out / piece).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the guard
def _every_setting():
    """Every project setting the code names: a feature's ``STAGED_KEY``, and the sections the Update carries
    (core/project_carry), which a new feature joins."""
    keys = set(PC.NAMES) | PC.TRANSFER_KEYS | PC.WRITTEN_KEYS | PC.MEDIA_SLOT_KEYS | PC.AUDIO_SLOT_KEYS
    pat = re.compile(r'^STAGED_KEY\s*=\s*"([a-z][a-z0-9_]+)"', re.M)
    for root, _dirs, files in os.walk(ROOT):
        for f in files:
            if f.endswith(".py"):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    keys |= set(pat.findall(fh.read()))
    from pinball_decryptor.plugins.stern import project_on_card as POC
    from pinball_decryptor.plugins.pedretti import formats
    keys |= {POC.COOP_KEY, POC.BATTLE_KEY, formats.TOTAN_KEY}
    return keys


def test_every_setting_says_whether_a_standard_card_carries_it():
    classed = PB.SETTINGS_CARRY | set(PB.SETTINGS_PART) | set(PB.SETTINGS_LEFT)
    missing = sorted(_every_setting() - classed)
    assert not missing, (
        "These project settings do not say whether a Standard card carries them. Add each to "
        "core/project_bundle.SETTINGS_CARRY (it goes on the card), SETTINGS_PART (part of it goes) or SETTINGS_LEFT "
        "(it does not, and why): %s" % ", ".join(missing))
    assert not (PB.SETTINGS_CARRY & set(PB.SETTINGS_LEFT))
    assert all(isinstance(why, str) and why for why in PB.SETTINGS_LEFT.values())


def test_the_features_added_since_5_december_are_carried():
    for key in ("mode_select", "practice_save", "practice_idle", "battle", "battle_idle", "insider", "own_clips"):
        assert key in PB.SETTINGS_CARRY, key


# ---------------------------------------------------------------- the features' settings
def test_practice_battle_insider_and_own_clips_go_and_come_back(tmp_path):
    side = {
        "mode_select": {"on": True},
        "practice_save": 30,
        "practice_idle": 90,
        "battle": {"on": True, "fighters": [[{"name": "GODZILLA", "picture": "battle/f1_1.png"}], []]},
        "battle_idle": 45,
        "insider": {"on": True, "team": [{"uuid": "u1", "initials": "AB", "name": "Abe"}]},
        "own_clips": [{"name": "c1", "clip": "x", "mode": "m1", "rel": "video/c1.mp4", "state": "own"}],
    }
    src = _project(tmp_path, side, files=[("battle/f1_1.png", b"\x89PNG battle")])
    out = tmp_path / "bundle"
    man = PB.assemble_settings(str(src), str(out))
    got = _carried(out, man)
    for k, v in side.items():
        assert got[k] == v, k
    # the battle's own files stay off unless ticked in
    assert [e["rel"] for e in man["files"]] == [".staged_changes.json"]
    assert any("Split Flipper Battle's own pictures" in w for w in man["left_out"])
    dst = _project(tmp_path, {}, name="extracted")
    lines = []
    PB.restore_settings(str(out), str(dst), log=lambda m, *a: lines.append(m))
    back = staged_changes.load(str(dst))
    for k, v in side.items():
        assert back[k] == v, k
    assert any("did not come back" in m and "Split Flipper Battle" in m for m in lines), lines


def test_the_battle_tick_carries_its_own_files(tmp_path):
    from pinball_decryptor.plugins.stern import project_on_card as POC
    src = _project(tmp_path, {"battle": {"on": True}},
                   files=[("battle/f1_1.png", b"\x89PNG battle"), ("battle/music_round1.wav", b"RIFF music")])
    assert PB.BATTLE_DIR not in POC._settings_dirs(str(src))
    POC.set_battle_media(str(src), True)
    assert POC.battle_media(str(src))
    dirs = POC._settings_dirs(str(src))
    assert PB.BATTLE_DIR in dirs
    out = tmp_path / "bundle"
    man = PB.assemble_settings(str(src), str(out), dirs=dirs)
    assert sorted(e["rel"] for e in man["files"]) == [".staged_changes.json", "battle/f1_1.png",
                                                      "battle/music_round1.wav"]
    assert not any("Split Flipper Battle" in w for w in man["left_out"])
    POC.set_battle_media(str(src), False)
    assert not POC.battle_media(str(src))


# ---------------------------------------------------------------- themes
def test_a_themes_video_look_goes_and_the_clips_own_profiles_do_not(tmp_path):
    from pinball_decryptor.core import colour_profile as cp
    look = cp._profile_dict(cp.Profile(saturation=0.0))
    side = {"scene_variants": {"names": ["Std", "Mono"], "video_on": {"2": True},
                               "clips": {"2": {"video/intro1.mp4": r"Z:\mine\clip.mp4"}}},
            "video_color_profiles": {"@2:theme video": look, "video/intro1.mp4": {"mode": "warm"}},
            "video_color_slots": {"@2:theme video": True, "video/intro1.mp4": True}}
    src = _project(tmp_path, side)
    out = tmp_path / "bundle"
    man = PB.assemble_settings(str(src), str(out))
    got = _carried(out, man)
    assert got["video_color_profiles"] == {"@2:theme video": look}
    assert got["video_color_slots"] == {"@2:theme video": True}
    assert "clips" not in got["scene_variants"]                      # they come back out of the card
    # the extract's own entries stay beside the look
    dst = _project(tmp_path, {"video_color_profiles": {"video/other.mp4": {"mode": "x"}}}, name="extracted")
    PB.restore_settings(str(out), str(dst))
    back = staged_changes.load(str(dst))
    assert back["video_color_profiles"] == {"video/other.mp4": {"mode": "x"}, "@2:theme video": look}
    assert back["scene_variants"]["video_on"] == {"2": True}


def test_a_card_cannot_slip_in_a_clips_profile_through_the_part_records(tmp_path):
    side = {"video_color_profiles": {"@2:theme video": {"m": 1}, "video/a.mp4": {"m": 2}}}
    raw = json.dumps(side).encode("utf-8")
    import hashlib
    out = tmp_path / "bundle"
    out.mkdir()
    h = hashlib.sha256(raw).hexdigest()
    (out / h).write_bytes(raw)
    (out / PB.MANIFEST).write_text(json.dumps({"format": 1, "kind": "settings", "files": [
        {"rel": ".staged_changes.json", "piece": h, "size": len(raw)}], "outside": []}), encoding="utf-8")
    dst = _project(tmp_path, {}, name="x")
    PB.restore_settings(str(out), str(dst))
    assert staged_changes.load(str(dst))["video_color_profiles"] == {"@2:theme video": {"m": 1}}


def test_a_themes_own_clips_come_back_out_of_the_extract(tmp_path):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    from pinball_decryptor.plugins.stern import theme_readback as TR
    proj = _project(tmp_path, {"scene_variants": {"names": ["Std", "Mono", "Night"]}},
                    files=[("video/intro1.mp4", b"stock"), ("video/intro1__PadThm2.mp4", b"theme 2"),
                           ("video/intro1__PadThm3.mp4", b"theme 3"), ("video/gone__PadThm2.mp4", b"no slot"),
                           ("video/intro2__PadThm9.mp4", b"no theme")])
    (proj / "video" / "intro2.mp4").write_bytes(b"stock 2")
    lines = []
    assert TR.restore_theme_clips(str(proj), log=lambda m, *a: lines.append(m)) == 2
    got = SV.theme_clips(str(proj))
    assert got == {"video/intro1.mp4": {2: os.path.abspath(str(proj / "video" / "intro1__PadThm2.mp4")),
                                        3: os.path.abspath(str(proj / "video" / "intro1__PadThm3.mp4"))}}
    assert any("theme the card's settings do not name" in m for m in lines), lines


# ---------------------------------------------------------------- what an Extract says
def test_left_out_names_what_the_card_could_not_carry(tmp_path):
    proj = _project(tmp_path, {"pokemon_pools": {"pools": {}}, "wifi_qr": {"on": True},
                               "coop_play": {"on": True}},
                    files=[("coop/1_a.png", b"pic")])
    words = PB.left_out(staged_changes.load(str(proj)), str(proj), PB.SETTINGS_DIRS, dropped={"secret name.png"})
    assert "the Pokemon encounter pools" in words
    assert any("Wi-Fi" in w for w in words)
    assert "the co-op characters' own pictures, clips and sounds" in words
    assert "1 file(s) the settings name from outside the project" in words
    assert not any("secret name" in w for w in words)              # the card never carries the author's file names


def test_a_look_that_follows_the_shared_profile_goes_as_its_own(tmp_path):
    from pinball_decryptor.core import colour_profile as cp
    src = _project(tmp_path, {"scene_variants": {"names": ["Std", "Mono"], "video_on": [2]}})
    cp.store_asset_profile(str(src), cp.Profile(saturation=0.0))
    out = tmp_path / "bundle"
    got = _carried(out, PB.assemble_settings(str(src), str(out)))
    assert "asset_color_profile" not in got                         # the shared profile itself is baked in files
    assert got["video_color_profiles"]["@2:theme video"]["saturation"] == 0.0
    dst = _project(tmp_path, {}, name="extracted")
    PB.restore_settings(str(out), str(dst))
    from pinball_decryptor.plugins.stern import scene_variants as SV
    assert SV.video_look(str(dst), 2).saturation == 0.0
