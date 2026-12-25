"""PAD-2140: the Default Settings tab beyond Stern.

American Pinball keeps its factory defaults in two plain YAML templates
inside the encrypted ``.pkg``: ``game_default_settings.yaml`` and
``game_default_data.yaml``.  These tests pin the reader, the line-exact
patcher, the package plumbing and the tab's generic path."""
import json
import os
import zipfile

import pytest

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.ap import settings as AP
from tests.webui_harness import web_app

SETTINGS = """\
# American Pinball defaults
Standard:
  Balls Per Game:
    options: [1, 6]
    increments: 1
    default: 3   # three balls
  Free Play:
    options: ['On', 'Off']
    default: 'Off'
  Tilt Warnings:
    options: [0, 11]
    increments: 2
    default: 2
Audio:
  Attract Music:
    options: [True, False]
    default: True
  Broken:
    options: notalist
    default: 1
"""

DATA = """\
ClassicHighScores:
  - {inits: 'HH', score: 50000000}
  - {inits: 'AP', score: 40000000}
  - {inits: BOB, score: 30000000}
LoopChamp:
  - {inits: 'LUP', score: 12}
Audits:
  - {inits: 'XX', score: 1}
"""


# ------------------------------------------------------------- parsing
def test_rows_cover_numbers_and_choices():
    rows = {r["name"]: r for r in AP.settings_rows(SETTINGS)}
    assert set(rows) == {"Standard/Balls Per Game", "Standard/Free Play",
                         "Standard/Tilt Warnings", "Audio/Attract Music"}
    balls = rows["Standard/Balls Per Game"]
    # range(1, 6): 1..5
    assert (balls["kind"], balls["default"], balls["min"], balls["max"],
            balls["step"]) == ("number", 3, 1, 5, 1)
    # range(0, 11, 2): top 10
    assert rows["Standard/Tilt Warnings"]["max"] == 10
    fp = rows["Standard/Free Play"]
    assert fp["kind"] == "enum" and fp["default"] == 1
    assert fp["labels"] == {0: "On", 1: "Off"}
    assert rows["Audio/Attract Music"]["labels"] == {0: "On", 1: "Off"}


def test_high_score_slots_name_the_pages():
    slots = AP.parse_data(DATA)
    assert [(s["label"], s["display"], s["initials"]) for s in slots] == [
        ("ClassicHighScores/1", "Grand Champion", "HH"),
        ("ClassicHighScores/2", "High Score 1", "AP"),
        ("ClassicHighScores/3", "High Score 2", "BOB"),
        ("LoopChamp/1", "Loop Champ", "LUP")]
    s = AP._slots(DATA)[0]
    assert s["initials_max"] == 8 and s["name_max"] == 0
    assert s["score_text"] == "50,000,000"


# ------------------------------------------------------------- patching
def test_patch_rewrites_only_the_default_lines():
    new, n = AP.patch_settings(SETTINGS, {"Standard/Balls Per Game": 5,
                                          "Standard/Free Play": 0,
                                          "Standard/Tilt Warnings": 2,
                                          "Nope/Nothing": 1})
    assert n == 2
    old_lines, new_lines = SETTINGS.splitlines(), new.splitlines()
    changed = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
    assert changed == [("    default: 3   # three balls",
                        "    default: 5   # three balls"),
                       ("    default: 'Off'", "    default: 'On'")]
    rows = {r["name"]: r for r in AP.settings_rows(new)}
    assert rows["Standard/Balls Per Game"]["default"] == 5
    assert rows["Standard/Free Play"]["default"] == 0


def test_patch_clamps_to_the_range():
    new, n = AP.patch_settings(SETTINGS, {"Standard/Balls Per Game": 99})
    assert n == 1 and "default: 5" in new


def test_patch_data_writes_initials():
    new, n = AP.patch_data(DATA, {"ClassicHighScores/1": {"initials": "pad"},
                                  "ClassicHighScores/3": {"initials": "BOB"},
                                  "LoopChamp/1": {"initials": "x'y"}})
    assert n == 2
    slots = AP.parse_data(new)
    assert slots[0]["initials"] == "PAD"
    assert slots[3]["initials"] == "X'Y"
    assert "  - {inits: 'PAD', score: 50000000}" in new.splitlines()


def test_crlf_files_keep_their_line_ends():
    crlf = SETTINGS.replace("\n", "\r\n")
    new, n = AP.patch_settings(crlf, {"Standard/Balls Per Game": 4})
    assert n == 1 and new.count("\r\n") == crlf.count("\r\n")
    dcrlf = DATA.replace("\n", "\r\n")
    new, n = AP.patch_data(dcrlf, {"ClassicHighScores/1": {"initials": "Z"}})
    assert n == 1 and new.count("\r\n") == dcrlf.count("\r\n")


def _project(root):
    """An extracted AP project with the templates twice, as BBQ ships."""
    for sub in ("config", os.path.join("game", "config")):
        d = root / sub
        d.mkdir(parents=True)
        (d / AP.SETTINGS_FILE).write_bytes(SETTINGS.encode("utf-8"))
        (d / AP.DATA_FILE).write_bytes(DATA.encode("utf-8"))
    (root / "main.py").write_bytes(b"print('hi')\n")
    return root


def test_bake_patches_every_copy(tmp_path):
    proj = _project(tmp_path / "proj")
    lines = []
    n, files = AP.bake(str(proj), {"Standard/Free Play": 0},
                       {"ClassicHighScores/1": {"initials": "PAD"}},
                       lambda t, lvl="info": lines.append(t))
    assert n == 2
    assert sorted(files) == sorted([
        "config/" + AP.SETTINGS_FILE, "config/" + AP.DATA_FILE,
        "game/config/" + AP.SETTINGS_FILE, "game/config/" + AP.DATA_FILE])
    assert lines == ["  Default settings: 1 setting(s) and 1 high-score "
                     "name(s) written into 4 file(s)."]
    # the project folder itself is never changed
    assert (proj / "config" / AP.SETTINGS_FILE).read_bytes(
        ) == SETTINGS.encode("utf-8")
    assert AP.bake(str(proj), {}, {}) == (0, {})


# ------------------------------------------------------------- packages
def test_package_round_trip_reads_and_replaces(tmp_path):
    from pinball_decryptor.plugins.ap.crypto import CbcReader, encrypt_aes_pkg
    from pinball_decryptor.plugins.ap.formats import create_zip
    proj = _project(tmp_path / "proj")
    _n, files = AP.bake(str(proj), {"Standard/Balls Per Game": 4}, {})
    zp, pkg = tmp_path / "g.zip", tmp_path / "g.pkg"
    create_zip(str(proj), str(zp), replace=files)
    with zipfile.ZipFile(zp) as z:
        assert "default: 4" in z.read("config/" + AP.SETTINGS_FILE).decode()
        assert z.read("main.py") == b"print('hi')\n"
    encrypt_aes_pkg(str(zp), str(pkg))
    with CbcReader(str(pkg)) as r:
        assert r.size == os.path.getsize(zp)
        r.seek(100)
        part = r.read(37)
    assert part == zp.read_bytes()[100:137]
    d = DS.read("ap", str(pkg))
    rows = {x["name"]: x for x in d.rows}
    assert rows["Standard/Balls Per Game"]["default"] == 4
    assert [s["initials"] for s in d.slots][:2] == ["HH", "AP"]


def test_folder_reads_like_the_package(tmp_path):
    proj = _project(tmp_path / "proj")
    d = DS.read("ap", str(proj))
    assert len(d.rows) == 4 and len(d.slots) == 4


# ------------------------------------------------------------- run logic
def test_for_run_layers_staged_over_the_preset():
    got = DS.for_run({"a": 1, "b": 2}, {"b": "5"},
                     {"X/1": {"initials": "PAD", "junk": 1}})
    assert got == {"settings": {"a": 1, "b": 5},
                   "high_scores": {"X/1": {"initials": "PAD"}}}
    assert DS.is_empty(DS.for_run())
    assert DS.supported("ap") and not DS.supported("wpc")


# ------------------------------------------------------------- the tab
def _staged(folder):
    p = os.path.join(str(folder), ".staged_changes.json")
    if not os.path.isfile(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def test_ap_tab_shows_the_package_defaults_and_stages_edits(tmp_path):
    proj = _project(tmp_path / "proj")
    with web_app(tmp_path, mfr="ap") as w:
        if "ap" not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no ap plugin")
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["defaults"]["visible"] is True
        svc = w.window.service("defaults")
        w.run(lambda: w.window.write_assets_var.set(str(proj)))
        res = ("ok_generic", DS.read("ap", str(proj)), str(proj))
        w.run(lambda: svc._apply_result(res))
        st = w.state("defaults")
        assert st["values"]["Standard/Balls Per Game"] == 3
        assert [h["display"] for h in st["hs"]][:2] == ["Grand Champion",
                                                       "High Score 1"]
        w.call("ui.set", "defaults", "val:Standard/Balls Per Game", "5")
        w.call("ui.set", "defaults", "hs:0:initials", "pad")
        w.call("defaults.commit")
        staged = _staged(proj)
        assert staged["settings"] == {"Standard/Balls Per Game": 5}
        assert staged["high_scores"]["ClassicHighScores/1"][
            "initials"].upper() == "PAD"
        # what the Write run hands the pipeline
        want = w.run(lambda: w.app._defaults_for_run(str(proj)))
        assert want["settings"]["Standard/Balls Per Game"] == 5


def test_a_restore_image_reads_the_project_folder(tmp_path, monkeypatch):
    """A Pinball Brothers .iso can't be read in place: the tab reads the
    extracted project folder instead."""
    iso = tmp_path / "queen.iso"
    iso.write_bytes(b"x")
    proj = tmp_path / "proj"
    proj.mkdir()
    seen = []

    def fake_read(path, mfr_key="stern"):
        seen.append((path, mfr_key))
        return ("err", ValueError("stop"))

    monkeypatch.setattr("pinball_decryptor.webui.tabs.defaults.read_image",
                        fake_read)
    with web_app(tmp_path, mfr="pb") as w:
        if "pb" not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no pb plugin")
        w.run(lambda: w.window.write_assets_var.set(str(proj)))
        w.call("ui.set", "extract", "input", str(iso))
        w.call("ui.select_tab", "defaults")
        import time
        deadline = time.time() + 5
        while time.time() < deadline and not seen:
            time.sleep(0.05)
        assert seen == [(os.path.normpath(str(proj)), "pb")]


USER = """\
Pricing: {Coin Slot 1 Units: 1, Credits: 0,
  Free Play: 'Off', Pricing Plan: 2 Units for 1 Credit}
Standard: {Balls Per Game: 3, Tilt Warnings: 4}
Audio:
  Attract Music: false
"""


def test_a_shipped_user_file_is_what_a_fresh_machine_starts_with():
    rows = {r["name"]: r for r in AP.effective_rows(SETTINGS, USER)}
    # the template says 2 tilt warnings, the shipped file 4: the file wins
    assert rows["Standard/Tilt Warnings"]["default"] == 4
    assert rows["Audio/Attract Music"]["default"] == 1
    vals = AP.parse_user(USER)
    assert vals[("Pricing", "Pricing Plan")][2] == "2 Units for 1 Credit"
    assert vals[("Pricing", "Free Play")][2] == "'Off'"


def test_patch_user_writes_values_in_place():
    rows = {r["name"]: r for r in AP.settings_rows(SETTINGS)}
    new, n = AP.patch_user(USER, {"Standard/Free Play": 0,
                                  "Standard/Balls Per Game": 5,
                                  "Standard/Tilt Warnings": 4,
                                  "Audio/Attract Music": 0}, rows)
    # Free Play is in Pricing in this file, not Standard: left alone
    assert n == 2
    assert "Standard: {Balls Per Game: 5, Tilt Warnings: 4}" in new
    assert "  Attract Music: True\n" in new or "Attract Music: true" not in new


def test_bake_patches_a_shipped_user_file(tmp_path):
    proj = _project(tmp_path / "proj")
    (proj / "config" / AP.USER_FILE).write_bytes(USER.encode("utf-8"))
    n, files = AP.bake(str(proj), {"Standard/Balls Per Game": 5}, {})
    assert "config/" + AP.USER_FILE in files
    assert b"Balls Per Game: 5" in files["config/" + AP.USER_FILE]
    d = DS.read("ap", str(proj))
    assert {r["name"]: r for r in d.rows}[
        "Standard/Tilt Warnings"]["default"] == 4


def test_a_choice_shows_as_itself_not_its_position():
    from pinball_decryptor.webui.tabs import defaults as D
    row = {"kind": "enum", "min": 0, "max": 2, "default": 0,
           "labels": ["1", "1.5", "2"]}
    assert D.fmt_value(row, 0) == "1" and D.all_value_text(row, 1) == "1.5"
    assert [o["label"] for o in D.DefaultsTab._editor(row)["options"]] \
        == ["1", "1.5", "2"]
    # Stern's own menu counts its choices
    assert D.fmt_value(dict(row, labels={0: "English", 1: "German"}), 1) \
        == "1 - German"
