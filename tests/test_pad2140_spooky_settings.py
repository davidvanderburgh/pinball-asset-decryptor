"""PAD-2140: the Default Settings tab on Spooky's P-ROC games.

Rick and Morty and Alice Cooper's Nightmare Castle run SkeletonGame, as
American Pinball's games do: their factory defaults are the same two YAML
templates, inside a ``.pkg`` with Spooky's own AES keys.  Spooky's other
games keep theirs inside the game program, and the tab says so."""
import os
import zipfile

import pytest

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.ap import settings as AP
from pinball_decryptor.plugins.spooky import settings as SP

SETTINGS = """\
Machine (Standard):
  Balls Per Game:
    options: [1, 9]
    increments: 1
    default: 3
Machine (Pricing):
  Free Play:
    options: ['Yes', 'No']
    default: 'Yes'
"""

DATA = """\
ClassicHighScores:
  - {inits: SPOOKY, score: 50000002}
  - {inits: ALICE, score: 40000001}
AliceHighScoreData:
  - {inits: SPOOKY, score: 5000000}
AliceTimeData:
  - {inits: SPOOKY, score: 240}
1v3CoOPScoreData2:
  - {inits: SPOOKY, score: 100000000}
ADVBloodDomeHSD:
  - {inits: RICK, score: 10, extra: 1}
Audits:
  - {inits: NOPE, score: 1}
"""


def _project(root):
    (root / "config").mkdir(parents=True)
    (root / "config" / AP.SETTINGS_FILE).write_text(SETTINGS)
    (root / "config" / AP.DATA_FILE).write_text(DATA)
    (root / "main.pyc").write_bytes(b"\0code")
    return root


def test_record_tables_get_readable_names():
    slots = AP.parse_data(DATA)
    assert [s["display"] for s in slots] == [
        "Grand Champion", "High Score 1", "Alice High Score", "Alice Time",
        "1v3 Co OP Score 2", "ADV Blood Dome"]
    # a record line with more fields after the score is still read
    assert slots[-1]["initials"] == "RICK"


def test_spooky_is_a_settings_maker():
    from pinball_decryptor.plugins.spooky.manufacturer import (
        SpookyManufacturer)
    assert SpookyManufacturer.capabilities.settings_editor
    assert "spooky" in DS.MODULES


@pytest.mark.parametrize("fmt,name", [("ac_pkg", "ac-gamecode.pkg"),
                                      ("rm_pkg", "rm-gamecode-x.pkg"),
                                      ("ac_pkg", "renamed.pkg")])
def test_package_reads_with_spookys_key(tmp_path, fmt, name):
    from pinball_decryptor.plugins.spooky.crypto import (AES_KEYS,
                                                         encrypt_aes_pkg)
    from pinball_decryptor.plugins.spooky.formats import create_zip
    proj = _project(tmp_path / "proj")
    _n, files = SP.bake(str(proj), {"Machine (Pricing)/Free Play": 1,
                                    "Machine (Standard)/Balls Per Game": 5},
                        {"ClassicHighScores/1": {"initials": "PAD"}})
    assert len(files) == 2
    zp, pkg = tmp_path / "g.zip", tmp_path / name
    create_zip(str(proj), str(zp), replace=files)
    with zipfile.ZipFile(zp) as z:
        assert z.read("main.pyc") == b"\0code"
    encrypt_aes_pkg(str(zp), str(pkg), AES_KEYS[fmt])
    d = DS.read("spooky", str(pkg))
    rows = {r["name"]: r for r in d.rows}
    assert rows["Machine (Standard)/Balls Per Game"]["default"] == 5
    assert rows["Machine (Pricing)/Free Play"]["default"] == 1
    assert d.slots[0]["initials"] == "PAD"


def test_other_spooky_games_say_why(tmp_path):
    (tmp_path / "proj").mkdir()
    with pytest.raises(ValueError, match="inside the game program"):
        SP.read(str(tmp_path / "proj"))
    other = tmp_path / "v2026.06.11.13.beetlejuice"
    other.write_bytes(b"\0" * 64)
    with pytest.raises(ValueError, match="inside the game program"):
        SP.read(str(other))


def test_alice_cooper_is_told_its_own_usb_name():
    from pinball_decryptor.plugins.spooky.games import (USB_NAMING,
                                                        USB_NAMING_BY_FORMAT)
    # its codeupdate takes ac-gamecode.pkg and nothing else
    assert USB_NAMING_BY_FORMAT["ac_pkg"] == "ac-gamecode.pkg"
    # Halloween's and Ultraman's games take only their own name
    assert USB_NAMING_BY_FORMAT["h78_pkg"] == "code_H78.pkg"
    assert USB_NAMING_BY_FORMAT["um_pkg"] == "code_UM.pkg"
    assert USB_NAMING[".pkg"].startswith("rm-gamecode")


# ------------------------------------------------ Halloween / Ultraman names
H78_SCORES = ("[CLASSIC]\nMAT\n20000000\nLRP\n15000000\nCON\n10000000\n"
              "RIL\n5000000\nLIN\n1000000\nF_M\n500000\n"
              "[LAST SCORES]\n10000\n20000\n30000\n40000\n50000\n")


def _h78_project(tmp_path, text=H78_SCORES):
    proj = tmp_path / "h78"
    (proj / "config").mkdir(parents=True)
    (proj / "config" / "default_highscores.config").write_text(
        text, newline="")
    return proj


def test_halloween_project_has_names_but_no_settings(tmp_path):
    d = SP.read(str(_h78_project(tmp_path)))
    assert d.rows == []
    assert [s["display"] for s in d.slots] == list(SP.HS_PLACES)
    assert d.slots[0]["initials"] == "MAT"
    assert d.slots[0]["score_text"] == "20,000,000"
    assert d.slots[5]["initials"] == "F_M"
    assert all(s["initials_max"] == 3 for s in d.slots)
    assert "can't be changed" in d.where


def test_halloween_names_are_written_and_bad_ones_left(tmp_path):
    crlf = H78_SCORES.replace("\n", "\r\n")
    proj = _h78_project(tmp_path, crlf)
    msgs = []
    n, files = SP.bake(str(proj), {"Machine (Pricing)/Free Play": 1},
                       {"CLASSIC/1": {"initials": "pad"},
                        "CLASSIC/2": {"initials": "P1!"},       # not A-Z
                        "CLASSIC/3": {"initials": "TOOLONG"},
                        "CLASSIC/6": {"initials": "ZZ"}},
                       log=lambda m, *a: msgs.append(m))
    assert n == 2
    text = files[SP.HS_REL].decode()
    assert text == crlf.replace("MAT\r\n", "PAD\r\n").replace(
        "F_M\r\n", "ZZ\r\n")
    assert any("only the high-score names" in m for m in msgs)
    # nothing to change: nothing written
    assert SP.bake(str(proj), None, {"CLASSIC/1": {"initials": "MAT"}}) \
        == (0, {})


def test_scores_file_without_classic_is_not_a_game(tmp_path):
    proj = _h78_project(tmp_path, "[LAST SCORES]\n1\n")
    with pytest.raises(ValueError, match="inside the game program"):
        SP.read(str(proj))


def test_tar_writer_swaps_in_the_baked_file(tmp_path):
    import tarfile
    from pinball_decryptor.plugins.spooky.formats import create_tar_gz
    proj = _h78_project(tmp_path)
    (proj / "keep.txt").write_text("same")
    out = tmp_path / "o.tar.gz"
    create_tar_gz(str(proj), str(out),
                  replace={SP.HS_REL: b"[CLASSIC]\nPAD\n1\n"})
    with tarfile.open(out) as tf:
        got = {m.name.replace("\\", "/"): tf.extractfile(m).read()
               for m in tf if m.isfile()}
    assert got[SP.HS_REL] == b"[CLASSIC]\nPAD\n1\n"
    assert got["keep.txt"] == b"same"


@pytest.mark.parametrize("name,title,first", [
    ("code_H78.pkg", "Halloween", "MAT"), ("code_UM.pkg", "Ultraman", "AAA")])
def test_real_unity_packages_read(name, title, first):
    path = os.path.join("D:/Pinball/images/Spooky", name)
    if not os.path.isfile(path):
        pytest.skip("no " + name)
    from pinball_decryptor.plugins.spooky.gpg import _find_gpg
    if not _find_gpg():
        pytest.skip("no gpg")
    d = SP.read(path)
    assert d.title == title and d.rows == [] and len(d.slots) == 6
    assert d.slots[0]["initials"] == first
