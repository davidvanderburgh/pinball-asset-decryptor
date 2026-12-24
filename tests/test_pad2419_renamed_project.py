"""PAD-2419: a project folder that was renamed (or moved, or copied) keeps every file the app saved inside it.

DoomWalrus666 updated a Godzilla project to a new code version and then renamed the new folder: every music mode
file was "not there any more", because the settings name each one by its full path under the old folder name.
"""
import json
import os

import pytest

from pinball_decryptor.core import checksums, staged_changes as SC


def _put(root, rel, text="x"):
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return str(p)


def _project(tmp_path):
    old = tmp_path / "Game (Godzilla Pro 1.17)"
    _put(old, "audio/idx0095.wav")
    _put(old, "audio/idx0762.wav")
    checksums.generate_checksums(str(old))
    return old


SLOT = "audio/idx0762.wav"


def test_music_mode_files_follow_a_renamed_project(tmp_path):
    from pinball_decryptor.plugins.stern import sound_modes as SM
    old = _project(tmp_path)
    f = _put(old, "Music mode files/idx0095 - kraken_loop (3).wav")
    SC.save(str(old), {"sound_modes": {"names": ["", "Tweaker"], "slots": {SLOT: {"2": f}}}})
    assert SC.load(str(old))["sound_modes"]["slots"][SLOT]["2"] == f
    new = tmp_path / "Daikaiju"
    os.rename(old, new)
    here = str(new / "Music mode files" / "idx0095 - kraken_loop (3).wav")
    for got in (SC.load(str(new)), SC.peek(str(new)), SC.derived(str(new), "t", lambda d: d)):
        assert got["sound_modes"]["slots"][SLOT]["2"] == here
    assert SM.load(str(new)).slots[SLOT][2] == here


@pytest.mark.parametrize("folder", sorted(SC.OWN_DIRS))
def test_every_folder_the_app_keeps_files_in_follows(tmp_path, folder):
    old = _project(tmp_path)
    f = _put(old, folder + "/a/b.wav")
    SC.save(str(old), {"audio": {SLOT: f}, "image": {"images/a.png": f}, "video_variants": {"video/a.mp4": [f]},
                       "some_later_feature": [{"deep": {"file": f}}]})
    new = tmp_path / "Renamed"
    os.rename(old, new)
    here = str(new / folder / "a" / "b.wav")
    got = SC.load(str(new))
    assert got["audio"][SLOT] == here and got["image"]["images/a.png"] == here
    assert got["video_variants"]["video/a.mp4"] == [here]
    assert got["some_later_feature"][0]["deep"]["file"] == here


def test_the_users_own_folder_in_the_project_follows_but_the_extracted_files_do_not(tmp_path):
    old = _project(tmp_path)
    mode = _put(old, "Music mode files/m.wav")
    mine = _put(old, "My replacements/theme.wav")
    stock = str(old / "audio" / "idx0095.wav")
    SC.save(str(old), {"audio": {SLOT: mine, "audio/idx0001.wav": stock},
                       "sound_modes": {"slots": {SLOT: {"2": mode}}}})
    new = tmp_path / "Renamed"
    os.rename(old, new)
    got = SC.load(str(new))["audio"]
    assert got[SLOT] == str(new / "My replacements" / "theme.wav")
    assert got["audio/idx0001.wav"] == stock           # another project's sound is never swapped for this one's


def test_a_path_that_works_or_is_nowhere_is_left_alone(tmp_path):
    old = _project(tmp_path)
    kept = _put(old, "Music mode files/kept.wav")
    gone = str(old / "Music mode files" / "gone.wav")
    new = tmp_path / "Copy"
    _put(new, "Music mode files/kept.wav")
    want = {"sound_modes": {"slots": {SLOT: {"2": kept, "3": gone}}}}
    (new / SC.SIDE_CAR).write_text(json.dumps(want))
    assert SC.load(str(new)) == want
    os.remove(kept)                                     # the first copy deleted while the app is open
    assert SC.load(str(new))["sound_modes"]["slots"][SLOT] == {
        "2": str(new / "Music mode files" / "kept.wav"), "3": gone}


def test_a_windows_path_is_found_on_any_system(tmp_path):
    new = tmp_path / "Renamed"
    here = _put(new, "Music mode files/a.wav")
    (new / SC.SIDE_CAR).write_text(json.dumps(
        {"sound_modes": {"slots": {SLOT: {"2": "Q:\\Old name\\Music mode files\\a.wav"}}}}))
    assert SC.load(str(new))["sound_modes"]["slots"][SLOT]["2"] == here


def test_a_project_renamed_before_its_update_carries_its_files(tmp_path):
    from pinball_decryptor.core import project_carry as PC
    old = _project(tmp_path)
    f = _put(old, "Music mode files/m.wav")
    SC.save(str(old), {"sound_modes": {"slots": {SLOT: {"2": f}}}})
    src = tmp_path / "Renamed first"
    os.rename(old, src)
    dst = tmp_path / "New version"
    _put(dst, "audio/idx0762.wav")
    moved = PC.carry_files(str(src), str(dst), PC.plan_files(str(src), str(dst)))
    SC.save(str(dst), PC.repoint(SC.load(str(src)), moved))
    assert SC.load(str(dst))["sound_modes"]["slots"][SLOT]["2"] == str(dst / "Music mode files" / "m.wav")
    final = tmp_path / "Renamed after"
    os.rename(dst, final)
    assert SC.load(str(final))["sound_modes"]["slots"][SLOT]["2"] == str(final / "Music mode files" / "m.wav")


def test_settings_saved_with_the_old_paths_follow_at_once(tmp_path):
    new = tmp_path / "Renamed"
    here = _put(new, "Music mode files/a.wav")
    SC.save(str(new), {"sound_modes": {"slots": {SLOT: {"2": str(tmp_path / "Old" / "Music mode files" / "a.wav")}}}})
    for got in (SC.load(str(new)), SC.peek(str(new))):
        assert got["sound_modes"]["slots"][SLOT]["2"] == here
