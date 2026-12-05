"""Simon (2026-12-04): a Stern Spike 2 card carries the project it was built from (plugins/stern/project_on_card.py):
on by default, off by default for a card built for sharing; the bundle goes in /games/.pad_project (a delivery may
make that folder); a card that carries a project says so and gives it back."""
import json
import os

import pytest

from pinball_decryptor.core import ext4_grow, project_bundle as PB
from pinball_decryptor.plugins.stern import project_on_card as POC

TEST_CARD = r"H:\CLAUDE - PAD WORK\Project test\built.raw"


def _sidecar(folder, data):
    (folder / ".staged_changes.json").write_text(json.dumps(data), encoding="utf-8")


def test_standard_by_default_built_for_sharing_too_and_the_choice_wins(tmp_path, monkeypatch):
    """Simon (2026-12-05): "we need three options" and "all settings which are in PAD should be included in the write
    unless the writer check the all off button" - Standard (the settings, none of the author's files) by default,
    a card built for sharing included."""
    _sidecar(tmp_path, {})
    assert POC.level(str(tmp_path)) == "standard" and POC.wanted(str(tmp_path)) is True
    from pinball_decryptor.core import card_extras
    monkeypatch.setattr(card_extras, "load_share", lambda project: True)
    assert POC.level(str(tmp_path)) == "standard"
    for lvl in POC.LEVELS:
        POC.set_level(str(tmp_path), lvl)
        assert POC.level(str(tmp_path)) == lvl
    assert POC.wanted(str(tmp_path)) is True                 # "full"
    POC.set_level(str(tmp_path), "minimum")
    assert POC.wanted(str(tmp_path)) is False
    with pytest.raises(ValueError):
        POC.set_level(str(tmp_path), "most")


def test_a_project_saved_with_the_old_tick_keeps_its_meaning(tmp_path):
    _sidecar(tmp_path, {POC.SWITCH_KEY: True})
    assert POC.level(str(tmp_path)) == "full"               # the tick carried the whole project
    _sidecar(tmp_path, {POC.SWITCH_KEY: False})
    assert POC.level(str(tmp_path)) == "minimum"
    POC.set_wanted(str(tmp_path), True)
    assert POC.level(str(tmp_path)) == "full"


def test_the_replace_tabs_picks_are_staged_again_not_carried(tmp_path):
    _sidecar(tmp_path, {"image": {"images\\a.png": "x"}, "video": {"video/b.mp4": "y"}, "audio": {}})
    assert POC.replaced_rels(str(tmp_path)) == {"images/a.png", "video/b.mp4"}


def test_a_delivery_may_make_the_project_folder_and_nothing_else():
    assert ext4_grow._makes_dir(PB.CARD_DIR + "/abc") == (PB.CARD_DIR, "")
    assert ext4_grow._makes_dir(PB.CARD_DIR + "/sub/abc") is None
    assert ext4_grow._makes_dir("other/abc") is None
    assert ext4_grow.BUNDLE_DIR == PB.CARD_DIR


def test_a_card_without_a_project_says_none(tmp_path):
    junk = tmp_path / "not a card.raw"
    junk.write_bytes(b"\0" * 4096)
    assert POC.card_manifest(str(junk)) is None and not POC.carries_project(str(junk))


@pytest.mark.skipif(not os.path.isfile(TEST_CARD), reason="the built test card is not on this PC")
def test_the_built_test_card_gives_its_project_back(tmp_path):
    man = POC.card_manifest(TEST_CARD)
    if not man:
        pytest.skip("the test card carries no project now")
    got = POC.read_from_card(TEST_CARD, str(tmp_path / "b"))
    assert got["files"] and PB.privacy_problems(str(tmp_path / "b")) == ""
    for e in got["files"]:
        assert os.path.isfile(tmp_path / "b" / e["piece"]), e["rel"]
