"""PAD-2204: scripts/stern_library.py keeps the Stern card library current:
the newest Release build of each game in its platform folder, replaced
builds in that folder's "older versions", custom cards never moved."""
import datetime
import importlib.util
import os

import pytest

from tests import stern_cards

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("stern_library", os.path.join(ROOT, "scripts", "stern_library.py"))
SL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SL)


@pytest.mark.parametrize("name, game, version, platform, release", [
    ("fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw.zip", "fallout_le", (0, 83, 0), "spike3", True),
    ("pokemon_le-0_82_0.Release.64G.sdcard-secure.raw", "pokemon_le", (0, 82, 0), "spike3", True),
    ("godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw", "godzilla_le", (1, 17, 0), "spike2", True),
    ("aerosmith-1_16_0.Release.8G.sdcard.raw", "aerosmith", (1, 16, 0), "spike2", True),
    ("turtles_pro-1_59_0.1987-upscaled.raw", "turtles_pro", (1, 59, 0), "spike2", False),
    ("GOT_LE-1_37.iso.zip", "got_le", (1, 37), "spike1", True),
    ("transformers_pin-1.0.18.iso", "transformers_pin", (1, 0, 18), "spike1", True),
])
def test_parse(name, game, version, platform, release):
    b = SL.parse(name)
    assert (b.game, b.version, b.platform, b.release) == (game, version, platform, release)
    assert not b.name.endswith(".zip")


@pytest.mark.parametrize("name", ["padkeys.json", "Godzilla Premium 1.16 Heisei Custom V1.5 Standard Edition.raw",
                                  "moved.log"])
def test_not_a_card(name):
    assert SL.parse(name) is None


def test_version_text():
    assert SL.parse("fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw").version_text == "0.83"
    assert SL.parse("godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw").version_text == "1.17"


def _touch(*parts):
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x")
    return path


def _library(tmp_path):
    lib = str(tmp_path)
    _touch(lib, "spike3", "fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw")
    _touch(lib, "spike3", "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw")
    _touch(lib, "spike3", "pokemon_le-0_82_0.Release.64G.sdcard-secure.raw")
    _touch(lib, "spike3", "pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw")
    _touch(lib, "spike3", "star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw")
    _touch(lib, "spike3", "padkeys.json")
    _touch(lib, "spike2", "turtles_pro-1_59_0.Release.8G.sdcard.raw")
    _touch(lib, "spike2", "turtles_pro-1_59_0.1987-upscaled.raw")
    _touch(lib, "spike2", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    _touch(lib, "spike2", "godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw")
    _touch(lib, "spike2", "older versions", "godzilla_le-1_15_0.Release.8G.sdcard.raw")
    _touch(lib, "spike1", "GOT_LE-1_37.iso")
    return lib


PAGE = """<a data-url="https://x/fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw.zip">
<a data-url="https://x/fallout_pro-0_83_0_spike3.Release.64G.sdcard-secure.raw.zip">
<a data-url="https://x/star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw.zip">
<a data-url="https://x/ac_dc_remastered-0_87_0_spike3.Release.64G.sdcard-secure.raw.zip">
<a data-url="https://x/GOT_PRO-1_37.iso.zip"><a data-url="https://x/GOT_LE-1_37.iso.zip">
<a data-url="https://x/GOT_LE-1_37.iso.zip"><a data-url="https://x/manual.pdf">"""


def test_compare(tmp_path):
    lib = _library(tmp_path)
    rows = {b.game: (status, have) for status, _u, b, have in SL.compare(SL.page_urls(PAGE), lib)}
    assert rows == {
        "fallout_le": ("UPDATE", (0, 82, 0)),
        "fallout_pro": ("OTHER_MODEL", None),
        "star_wars_elg": ("HAVE", (1, 10, 0)),
        "ac_dc_remastered": ("NEW_GAME", None),
        "got_pro": ("OTHER_MODEL", None),
        "got_le": ("HAVE", (1, 37)),
    }
    assert [r[2].game for r in SL._wanted(SL.compare(SL.page_urls(PAGE), lib))] == ["fallout_le", "ac_dc_remastered"]


def test_archive_moves_only_replaced_release_builds(tmp_path, monkeypatch):
    lib = _library(tmp_path)
    monkeypatch.setattr(SL, "compact_card", lambda path, log=print: 0)
    assert SL.archive(lib, "spike3", dry_run=True, log=lambda *a: None)
    assert os.path.exists(os.path.join(lib, "spike3", "fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw"))

    when = datetime.datetime(2026, 12, 18, 12, 0)
    for plat in SL.PLATFORMS:
        SL.archive(lib, plat, log=lambda *a: None, now=when)
    assert sorted(os.listdir(os.path.join(lib, "spike3"))) == [
        "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw", "older versions", "padkeys.json",
        "pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw",
        "star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw"]
    old = os.path.join(lib, "spike3", "older versions")
    assert sorted(os.listdir(old)) == ["fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw", "moved.log",
                                       "pokemon_le-0_82_0.Release.64G.sdcard-secure.raw"]
    log = open(os.path.join(old, "moved.log"), encoding="utf-8").read().splitlines()
    assert log[0] == ("2026-12-18 12:00  fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw -> older versions  "
                      "(newest is fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw)")
    # Spike 2: the replaced Godzilla goes, the custom upscale and the only Turtles Release stay
    assert sorted(os.listdir(os.path.join(lib, "spike2"))) == [
        "godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw", "older versions",
        "turtles_pro-1_59_0.1987-upscaled.raw", "turtles_pro-1_59_0.Release.8G.sdcard.raw"]
    assert sorted(os.listdir(os.path.join(lib, "spike2", "older versions"))) == [
        "godzilla_le-1_15_0.Release.8G.sdcard.raw", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "moved.log"]
    assert os.listdir(os.path.join(lib, "spike1")) == ["GOT_LE-1_37.iso"]
    # a second pass moves nothing
    assert all(SL.archive(lib, plat, log=lambda *a: None) == [] for plat in SL.PLATFORMS)


def test_a_newer_build_in_older_versions_is_never_beaten_by_an_older_top_one(tmp_path, monkeypatch):
    """A top-folder build older than one already archived is itself replaced."""
    lib = str(tmp_path)
    monkeypatch.setattr(SL, "compact_card", lambda path, log=print: 0)
    _touch(lib, "spike2", "older versions", "godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw")
    _touch(lib, "spike2", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    assert [os.path.basename(p) for p in SL.archive(lib, "spike2", log=lambda *a: None)] == [
        "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"]


def test_tests_find_archived_cards(tmp_path):
    lib = _library(tmp_path)
    top = os.path.join(lib, "spike3", "fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw")
    assert stern_cards.card(top) == top
    old = os.path.join(lib, "spike3", "older versions", os.path.basename(top))
    os.makedirs(os.path.dirname(old))
    os.replace(top, old)
    assert stern_cards.card(top) == old
    assert stern_cards.in_library(os.path.join(lib, "spike3"), os.path.basename(top)) == old
    missing = os.path.join(lib, "spike3", "nothing.raw")
    assert stern_cards.card(missing) == missing


def test_s3run_falls_back_to_older_versions():
    text = open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8").read()
    assert '/older versions/$(basename "$CARD")' in text
