"""PAD-2494: the Modes page's editor for the game's own modes on every maker but Stern (core/stock_files.py and
webui/modes_own.py): what it lists for each shipped port, what it writes, and that the build's own check takes it."""
import glob
import importlib
import importlib.util
import json
import os
import sys

import pytest

from pinball_decryptor.core import stock_files as SF

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {"jjp": "jjp_emu/modes/ports", "spk": "spooky_emu/modes/ports", "pb": "pb_modes/ports",
         "bof": "bof_emu/modes/ports", "proc": "proc_modes/ports"}
FILES = [(k, p) for k, d in PORTS.items() for p in sorted(glob.glob(os.path.join(HERE, "tools", d, "*.json")))
         if not p.endswith(".live.json")]
IDS = ["%s-%s" % (k, os.path.basename(p)[:-5]) for k, p in FILES]


def _load(rel):
    path = os.path.join(HERE, "tools", rel)
    d = os.path.dirname(path)
    sys.path.insert(0, d)
    try:
        spec = importlib.util.spec_from_file_location(os.path.basename(rel)[:-3] + "_pad2494", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(d)
    return mod


@pytest.fixture(scope="module")
def spk():
    return _load("spooky_emu/modes/mkspkmodes.py")


@pytest.fixture(scope="module")
def jjp():
    return _load("jjp_emu/mkjjpmodes.py")


def _port(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_the_ports_are_found():
    assert {k for k, _p in FILES} == set(PORTS)


@pytest.mark.parametrize("kind,path", FILES, ids=IDS)
def test_every_port_lists_its_modes_or_says_why_not(kind, path):
    port = _port(path)
    rows, why = SF.own_modes(port), SF.why_not(port)
    assert bool(rows) != bool(why)
    if why:
        assert not why.endswith(".")                            # the page puts it at the end of a sentence
        return
    assert len({r["name"] for r in rows}) == len(rows) == len({r["label"] for r in rows})
    for r in rows:
        assert r["label"].strip() and r["takes"] and set(r["takes"]) <= set(SF.KEYS)
        if "shots_off" in r["takes"]:
            assert r["shots"] and (kind == "jjp" or not [s for s in r["shots"] if SF.NEVER.search(s)])
        assert kind == "jjp" or not set(r["takes"]) & {"seconds", "shots_add"}


@pytest.mark.parametrize("kind,path", FILES, ids=IDS)
def test_the_check_takes_everything_the_editor_writes(kind, path, tmp_path, spk, jjp):
    port = _port(path)
    d = str(tmp_path)
    rows = SF.own_modes(port)
    switches = list(port.get("switches") or ())
    n = 0
    for start in range(0, len(rows), SF.MAX_STOCK):             # a folder at a time: the game reads 32 files
        for r in rows[start:start + SF.MAX_STOCK]:
            n += 1
            for key, value in (("points", "5,000"), ("points_x", "2.5") if n % 2 else ("points", "70"),
                               ("seconds", "45"), ("shots_off", r["shots"][:3]),
                               ("shots_add", "%s:%s" % (switches[0] if switches else "", (r["shots"] or [""])[0]))):
                if key in r["takes"]:
                    SF.set_key(d, port, r["name"], key, value)
        if kind == "jjp":
            _m, problems = jjp.check_modes(d, port)
        else:
            problems = spk.check_stock(d, port)
        assert problems == []
        got = {m["name"]: m for m in SF.state(d, port)["modes"]}
        for r in rows[start:start + SF.MAX_STOCK]:
            assert got[r["name"]]["values"] and not got[r["name"]].get("gone")
            SF.reset(d, port, r["name"])
        assert os.listdir(d) == []


PORT = {"switches": ["ramp", "orbit"], "stock": {"can_change": True, "classes": {
    "Mode": {"timer": True, "points": True, "shots": True},
    "CandyLaneMode": {"timer": True, "points": True, "shots": True},
    "QuietMode": {"timer": True, "points": False, "shots": False}},
    "objects": {"cl_mode": "CandyLaneMode", "quiet_mode": "QuietMode"}, "shots": [{"id": 1, "name": "ramp_left", "display": "LEFT RAMP"}]}}


def _row(folder, name="cl_mode"):
    return next(m for m in SF.state(str(folder), PORT)["modes"] if m["name"] == name)


def test_a_file_made_by_hand_keeps_its_name_and_comments(tmp_path):
    f = tmp_path / "mine.stock"
    f.write_bytes(b"# my notes\r\nmode = CandyLaneMode\r\npoints_x = 3   # triple\r\nseconds = 60\r\n")
    assert _row(tmp_path)["file"] == "mine.stock"               # it names the class; the row is the game's object
    SF.set_key(str(tmp_path), PORT, "cl_mode", "points_x", "4")
    SF.set_key(str(tmp_path), PORT, "cl_mode", "seconds", "")
    assert f.read_bytes() == b"# my notes\nmode = CandyLaneMode\npoints_x = 4   # triple\n"
    assert os.listdir(str(tmp_path)) == ["mine.stock"]


def test_a_set_amount_and_a_multiplier_replace_each_other(tmp_path):
    d = str(tmp_path)
    SF.set_key(d, PORT, "cl_mode", "points_x", "2")
    SF.set_key(d, PORT, "cl_mode", "points", "5,000")
    assert _row(d)["values"] == {"points": "5000"}
    SF.set_key(d, PORT, "cl_mode", "points_x", "0.5")
    assert _row(d)["values"] == {"points_x": "0.5"}
    SF.set_key(d, PORT, "cl_mode", "points_x", "")              # the last change gone, the file goes
    assert os.listdir(d) == []


@pytest.mark.parametrize("key,value", [("points", "0"), ("points", "-5"), ("points", "1.5"), ("points", "x"),
                                       ("points", "9" * 14), ("points_x", "0"), ("points_x", "nan"),
                                       ("points_x", "2000"), ("seconds", "9999"), ("shots_off", "nope"),
                                       ("shots_add", "nope:ramp_left"), ("shots_add", "ramp:nope"),
                                       ("shots_add", "ramp"), ("mode", "Other"), ("off", "1")])
def test_a_wrong_value_is_refused_and_nothing_is_written(tmp_path, key, value):
    with pytest.raises(ValueError):
        SF.set_key(str(tmp_path), PORT, "cl_mode", key, value)
    assert os.listdir(str(tmp_path)) == []


def test_a_change_a_mode_does_not_take_is_refused(tmp_path):
    assert _row(tmp_path, "quiet_mode")["takes"] == ["seconds"]
    with pytest.raises(ValueError):
        SF.set_key(str(tmp_path), PORT, "quiet_mode", "points", "5")


def test_a_file_for_a_mode_the_game_lacks_can_only_go(tmp_path):
    (tmp_path / "old.stock").write_text("mode = GoneMode\npoints = 5\n")
    m = _row(tmp_path, "GoneMode")
    assert m["gone"] and m["takes"] == []
    SF.reset(str(tmp_path), PORT, "GoneMode")
    assert os.listdir(str(tmp_path)) == []


def test_reset_leaves_other_modes_files_alone(tmp_path):
    d = str(tmp_path)
    SF.set_key(d, PORT, "cl_mode", "points", "5")
    SF.set_key(d, PORT, "quiet_mode", "seconds", "5")
    (tmp_path / "1_mine.mode").write_text("name = Mine\n")
    SF.reset(d, PORT, "cl_mode")
    assert sorted(os.listdir(d)) == ["1_mine.mode", "quiet_mode.stock"]


def test_the_limits_are_the_checkers(spk, jjp):
    assert (SF.NEVER.pattern, SF.NEVER.flags) == (spk.STOCK_NEVER.pattern, spk.STOCK_NEVER.flags)
    assert SF.MAX_STOCK == spk.MAX_STOCK
    assert set(SF.KEYS) | {"mode"} == set(jjp.STOCK_KEYS) | {"mode"}


PAGES = {"jjp": "modes_jjp", "spk": "modes_spooky", "pb": "modes_pb", "bof": "modes_bof", "apm": "modes_proc",
         "dpm": "modes_proc", "s1m": "modes_proc", "cgm": "modes_proc", "pgm": "modes_proc"}


@pytest.mark.parametrize("ns", sorted(PAGES))
def test_each_page_has_the_calls_it_says_it_has(ns):
    mod = importlib.import_module("pinball_decryptor.webui." + PAGES[ns])
    names = {n for c in vars(mod).values() if isinstance(c, type) for n in dir(c)}
    if SF.offered(ns):
        assert {"_%s_own" % ns, ns + "_own_set", ns + "_own_reset"} <= names
    else:
        assert ns in ("s1m", "cgm", "pgm")          # their runtime plays rules of its own and changes no mode


def test_the_same_makers_by_page_and_by_plugin():
    assert all(SF.offered(p) and SF.offered(m) for p, m in SF.PAGES.items())
    assert not SF.offered("stern") and not SF.offered("williams")


def test_changed_modes_go_without_a_custom_mode(tmp_path, monkeypatch):
    from pinball_decryptor.webui import modes_jjp as M
    monkeypatch.setattr(M.CM, "title_dir", lambda label, seed=True: str(tmp_path))
    assert not M._has_stock("Any")
    (tmp_path / "a.stock").write_text("mode = cl_mode\npoints = 5\n")
    assert M._has_stock("Any")


def test_the_chaka_guns_n_roses_lists_the_modes_of_the_game_it_is_built_on():
    from pinball_decryptor.core import stock_files
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    a, b = (CM.load_port(n) for n in ("GunsNRoses-v03.03", "CHAKAs_LOTLJ_V1.0_GNR_LE_3.03"))
    for key in ("exported_symbols", "mode_classes", "mode_vtable", "hooks", "switches"):
        assert a[key] == b[key], key            # the same game program, so its modes are the same
    assert len(stock_files.own_modes(b)) == 31 and stock_files.own_modes(a) == stock_files.own_modes(b)
