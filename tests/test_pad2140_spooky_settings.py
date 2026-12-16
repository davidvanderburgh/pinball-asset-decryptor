"""PAD-2140: the Default Settings tab on Spooky's P-ROC games.

Rick and Morty and Alice Cooper's Nightmare Castle run SkeletonGame, as
American Pinball's games do: their factory defaults are the same two YAML
templates, inside a ``.pkg`` with Spooky's own AES keys.  Spooky's other
games keep theirs inside the game program, and the tab says so."""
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
    assert USB_NAMING[".pkg"].startswith("rm-gamecode")
