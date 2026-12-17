"""PAD-2140: Jersey Jack default settings and high-score names.

All game data here is made up in the shape a JJP boot writes (vf/info/
adj_info.json, 288-byte score records): no real title's files.
"""
import importlib.util
import json
import os
import struct
import sys

import pytest

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import settings as JS

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(HERE, "tools", "jjp_emu")

ADJ = {
    "json_schema_version": 1,
    "hidden": [{"name": "Credits", "filename": "credits", "valtype": "Int64",
                "default": "0", "min": "0", "max": "99"}, None],
    "pricing": [{"name": "Free Play", "filename": "freeplay", "subhead": "BASIC",
                 "valtype": "YesNo", "default": "1", "min": "0", "max": "1",
                 "description": "Play without coins"},
                {"name": "Coin Value", "filename": "costl01", "subhead": "BASIC",
                 "valtype": "Currency", "default": "100", "min": "0",
                 "max": "10000", "description": ""}, None],
    "game": [{"name": "Balls Per Game", "filename": "ballspergame",
              "subhead": "", "valtype": "Int64", "default": "3", "min": "1",
              "max": "10", "description": "Balls in each game."},
             {"name": "Bad", "filename": "../x", "valtype": "Int64"}, None],
    "high_score": [{"name": "Delivery Champ Credits",
                    "filename": "deliverychampcredit2", "valtype": "Int64",
                    "default": "1", "min": "0", "max": "10"}, None],
    "_end": None,
}


def rec(name, score):
    return name.encode().ljust(JS.NAME_LEN, b"\0") + struct.pack("<q", score) \
        + b"\0" * (JS.RECORD - JS.NAME_LEN - 8)


TABLE = rec("CHAMPION", 900) + rec("ALPHA", 500) + rec("BRAVO", 400)
CHAMP = rec("CHARLIE", 50)


def boot():
    return JS.Boot("FakeGame", "01.00", ADJ,
                   {"high_scores4": TABLE, "deliverychamp4": CHAMP,
                    "today_high_scores2": rec("X", 1)})


def test_registered_and_tab_on():
    assert DS.supported("jjp")
    assert DS.module_for("jjp") is JS
    from pinball_decryptor.plugins.jjp.manufacturer import JJPManufacturer
    assert JJPManufacturer.capabilities.settings_editor
    assert JS.READS_ISO


def test_rows():
    rows = {r["name"]: r for r in JS.rows_from(ADJ)}
    assert set(rows) == {"freeplay", "costl01", "ballspergame",
                         "deliverychampcredit2"}          # hidden + bad skipped
    fp = rows["freeplay"]
    assert fp["kind"] == "toggle" and fp["default"] == 1
    assert fp["group"] == "Pricing: Basic"
    assert fp["help"] == "Play without coins."
    assert rows["costl01"]["help"] == "In cents: 100 is $1.00."
    b = rows["ballspergame"]
    assert (b["kind"], b["default"], b["min"], b["max"]) == ("number", 3, 1, 10)
    assert b["group"] == "Game"


def test_slots():
    slots = JS.slots_from(boot().misc, ADJ)
    labels = [s["label"] for s in slots]
    assert labels == ["high_scores4/0", "high_scores4/1", "high_scores4/2",
                      "deliverychamp4/0"]                  # today's table skipped
    assert slots[0]["display"] == "Grand Champion"
    assert slots[0]["initials"] == "CHAMPION" and slots[0]["score_text"] == "900"
    assert slots[1]["display"] == "High Score 1"
    assert slots[3]["display"] == "Delivery Champ"


def test_seed_only_changes():
    n, text = JS.seed_text(boot(), {"freeplay": 0, "ballspergame": 3,
                                    "costl01": 99999, "nosuch": 4},
                           {"high_scores4/0": {"initials": "pad"},
                            "high_scores4/1": {"initials": "ALPHA"},
                            "high_scores4/2": {"initials": "bad<name"},
                            "deliverychamp4/0": {"initials": "dvb"}})
    game, files = JS.parse_seed(text)
    assert game == "FakeGame"
    assert files["vf/adj/freeplay"] == struct.pack("<q", 0)
    assert files["vf/adj/costl01"] == struct.pack("<q", 10000)   # clamped
    assert "vf/adj/ballspergame" not in files                    # the default
    assert n == 4
    hs = JS.records(files["vf/misc/high_scores4"])
    assert hs == [("PAD", 900), ("ALPHA", 500), ("BRAVO", 400)]
    assert JS.records(files["vf/misc/deliverychamp4"]) == [("DVB", 50)]
    assert all(not p.startswith("/") and ".." not in p for p in files)
    assert JS.seed_text(boot(), {"ballspergame": 3}, {}) == (0, "")


def _game_dir(root, adj=ADJ, misc=None, factory=None):
    g = root / "FakeGame"
    (g / "vf" / "info").mkdir(parents=True)
    (g / "vf" / "info" / "adj_info.json").write_text(json.dumps(adj))
    (g / "vf" / "info" / "game_info.json").write_text(json.dumps(
        {"game_name": "FakeGame", "software_version": "01.00",
         "serial_number": "SECRET-SERIAL"}))
    (g / "vf" / "misc").mkdir()
    for n, b in (misc or {}).items():
        (g / "vf" / "misc" / n).write_bytes(b)
    if factory is not None:
        f = g / JS.FACTORY_DIR
        (f / "misc").mkdir(parents=True)
        (f / "info.json").write_text(json.dumps({"game": "FakeGame",
                                                 "version": "01.00"}))
        (f / "adj_info.json").write_text(json.dumps(adj))
        for n, b in factory.items():
            (f / "misc" / n).write_bytes(b)
    return g


@pytest.fixture
def places(tmp_path, monkeypatch):
    jail, cache = tmp_path / "jail", tmp_path / "cache"
    jail.mkdir()
    monkeypatch.setenv("PAD_JJP_GAME_ROOTS", str(jail))
    monkeypatch.setenv("PAD_JJP_FACTORY_DIR", str(cache))
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    return jail, cache


def _cached_text(cache):
    out = ""
    for dp, _dn, fns in os.walk(cache):
        for fn in fns:
            with open(os.path.join(dp, fn), "rb") as f:
                out += f.read().decode("latin-1")
    return out


def test_live_vf_cached_once(places):
    jail, cache = places
    assert JS.find_boot("FakeGame") is None
    g = _game_dir(jail, misc={"high_scores4": TABLE})
    b = JS.find_boot("FakeGame")
    assert b.version == "01.00" and b.misc["high_scores4"] == TABLE
    assert "SECRET-SERIAL" not in _cached_text(cache)      # never the key's
    # played later: the cache keeps the names it saw first
    (g / "vf" / "misc" / "high_scores4").write_bytes(rec("PLAYER", 1) * 3)
    assert JS.find_boot("FakeGame").misc["high_scores4"] == TABLE
    # the emulator gone: the cache still answers
    import shutil
    shutil.rmtree(g)
    assert JS.find_boot("FakeGame").misc["high_scores4"] == TABLE


def test_runtime_record_wins(places):
    jail, cache = places
    _game_dir(jail, misc={"high_scores4": rec("PLAYER", 1) * 3},
              factory={"high_scores4": TABLE, "deliverychamp4": CHAMP})
    b = JS.find_boot("FakeGame")
    assert b.misc == {"high_scores4": TABLE, "deliverychamp4": CHAMP}
    assert JS.load_boot(str(cache / "FakeGame")).misc == b.misc
    # a seeded boot's record lacks the seeded table: the cache keeps it
    import shutil
    shutil.rmtree(jail / "FakeGame")
    _game_dir(jail, factory={"deliverychamp4": rec("NEW", 7)})
    b = JS.find_boot("FakeGame")
    assert b.misc["high_scores4"] == TABLE
    assert b.misc["deliverychamp4"] == rec("NEW", 7)


def test_read_and_bake(places, monkeypatch, tmp_path):
    jail, _cache = places
    iso = tmp_path / "FakeGame-v01.00.iso"
    iso.write_bytes(b"\0")
    monkeypatch.setattr(CM, "label_for_card", lambda p: "FakeGame-v01.00")
    monkeypatch.setattr(CM, "load_port", lambda label: {"game": "FakeGame"})
    with pytest.raises(JS.JjpSettingsError) as e:
        DS.read("jjp", str(iso))
    assert "Emulate tab" in str(e.value)
    _game_dir(jail, factory={"high_scores4": TABLE})
    d = DS.read("jjp", str(iso))
    assert [r["name"] for r in d.rows][:2] == ["freeplay", "costl01"]
    assert d.slots[0]["display"] == "Grand Champion"
    n, files = JS.bake(str(iso), {"freeplay": 0}, {})
    assert n == 1 and list(files) == [JS.SEED_NAME]


def test_write_seed_into_mode_folder(places, monkeypatch):
    jail, _cache = places
    monkeypatch.setattr(CM, "load_port", lambda label: {"game": "FakeGame"})
    want = {"settings": {"ballspergame": 5}, "high_scores": {}}
    logs = []
    # never booted: nothing written, said plainly
    assert JS.write_seed("FakeGame-v01.00", want, log=lambda m, s: logs.append(s)) == 0
    assert "warning" in logs
    _game_dir(jail, factory={"high_scores4": TABLE})
    assert JS.write_seed("FakeGame-v01.00", want) == 1
    folder = CM.title_dir("FakeGame-v01.00", seed=False)
    seed = os.path.join(folder, JS.SEED_NAME)
    with open(seed, "rb") as f:
        raw = f.read()
    assert b"\r" not in raw
    assert JS.parse_seed(raw.decode())[1] == {"vf/adj/ballspergame": struct.pack("<q", 5)}
    assert CM.read_cfg(os.path.join(folder, "title.cfg")).get("game") == "FakeGame"
    assert not any(f.endswith(".mode") for f in os.listdir(folder))
    # back to stock: the seed goes
    assert JS.write_seed("FakeGame-v01.00", DS.EMPTY) == 0
    assert not os.path.exists(seed)


def _mk():
    path = os.path.join(RIG, "mkjjpmodes.py")
    sys.path.insert(0, RIG)
    try:
        spec = importlib.util.spec_from_file_location("mkjjpmodes_pad2140", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(RIG)
    return mod


def test_build_carries_the_seed(tmp_path):
    mm = _mk()
    assert mm.SEED_FILE == JS.SEED_NAME
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = FakeGame\n")
    _modes, problems = mm.check_modes(str(d))
    assert any("no .mode" in p for p in problems)
    (d / JS.SEED_NAME).write_text("game FakeGame\nvf/adj/freeplay 0000000000000000\n")
    _modes, problems = mm.check_modes(str(d))
    assert not problems
    assert JS.SEED_NAME in [fn for fn, _p in mm.folder_files(str(d))]


def test_runtime_reads_the_seed():
    with open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8") as f:
        c = f.read()
    assert '"%s/pad_defaults.seed"' in c and '"wbx"' in c   # never over the machine's own
    assert c.index("seed_defaults();") < c.index("read_version_line();")
    assert 'getenv("PAD_JJP_EMU")' in c
    with open(os.path.join(RIG, "run_game.sh"), encoding="utf-8") as f:
        assert "export PAD_JJP_EMU=1" in f.read()
