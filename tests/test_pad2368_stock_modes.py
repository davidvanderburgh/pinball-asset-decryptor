"""PAD-2368: .stock files (the game's own modes, changed) off JJP and P-ROC: said when unused, checked where used."""
import glob
import importlib.util
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = sorted(glob.glob(os.path.join(ROOT, "tools", "spooky_emu", "modes", "ports", "*.json"))
               + glob.glob(os.path.join(ROOT, "tools", "bof_emu", "modes", "ports", "*.json"))
               + glob.glob(os.path.join(ROOT, "tools", "pb_modes", "ports", "*.json")))


@pytest.fixture(scope="module")
def mk():
    p = os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py")
    spec = importlib.util.spec_from_file_location("mkspk2368", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _port(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _maker_check(mk, path):
    """The check the maker's own tab runs: Spooky's, BoF's or Pinball Brothers'."""
    for folder, name in (("bof_emu/modes", "mkbofmodes"), ("pb_modes", "mkpbmodes")):
        if folder.split("/")[0] in path.replace("\\", "/"):
            p = os.path.join(ROOT, "tools", *folder.split("/"), name + ".py")
            spec = importlib.util.spec_from_file_location(name + "2368", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.check
    return mk.check_modes


@pytest.mark.parametrize("path", PORTS, ids=[os.path.basename(p)[:-5] for p in PORTS])
def test_a_stock_file_is_never_ignored_without_a_word(mk, path, tmp_path):
    port, check = _port(path), _maker_check(mk, path)
    (tmp_path / "bad.stock").write_text("mode = NoSuchModeHere\npoints_x = 2\n")
    _m, problems = check(str(tmp_path), port)
    assert any("bad.stock" in p for p in problems), problems
    assert not any("no .mode files" in p for p in problems)          # the file is what is wrong, not the folder


@pytest.mark.parametrize("path", PORTS, ids=[os.path.basename(p)[:-5] for p in PORTS])
def test_each_mode_the_port_lists_can_be_changed(mk, path, tmp_path):
    port = _port(path)
    if mk.engine(port) == "proc":
        pytest.skip("every mode takes every key")
    stock = port.get("stock") or {}
    if not stock.get("modes"):
        (tmp_path / "a.stock").write_text("mode = x\npoints = 5\n")
        assert "a.stock: not used on" in mk.check_stock(str(tmp_path), port)[0]
        return
    sws = set(port["switches"])
    for mode, takes in stock["modes"].items():
        assert set(takes) <= {"points", "shots_off"} and takes, mode
        off = takes.get("shots_off")
        assert off in (None, "*") or (off and set(off) <= sws), mode
        text = "mode = %s\n" % mode
        if takes.get("points"):
            text += "points_x = 2\n"
        if off:
            text += "shots_off = %s\n" % (next(s for s in port["switches"] if s and not mk.STOCK_NEVER.search(s)) if off == "*" else " ".join(off))
        (tmp_path / "a.stock").write_text(text)
        assert mk.check_stock(str(tmp_path), port) == [], mode


def test_what_a_mode_cannot_take_is_named(mk, tmp_path):
    port = {"title": "A Game", "switches": ["ramp", "loop"], "stock": {"modes": {
        "Quiet": {"shots_off": ["ramp"]}, "Loud": {"points": True}, "Any": {"points": True, "shots_off": "*"}}}}

    def said(text):
        (tmp_path / "a.stock").write_text(text)
        return "\n".join(mk.check_stock(str(tmp_path), port))
    assert "Quiet makes no awards of its own" in said("mode = Quiet\npoints = 5\n")
    assert "Quiet does not use loop (it uses ramp)" in said("mode = Quiet\nshots_off = loop\n")
    assert "can't take a switch away" in said("mode = Loud\nshots_off = loop\n")
    assert said("mode = Any\npoints_x = 2\nshots_off = loop ramp\n") == ""
    assert "seconds works on Jersey Jack" in said("mode = Any\npoints_x = 2\nseconds = 3\n")
    assert "Loud" in said("mode = Lound\npoints = 5\n")
    (tmp_path / "b.stock").write_text("mode = Any\npoints = 5\n")
    assert "a.stock already changes Any" in said("mode = Any\npoints_x = 2\n")


def test_the_machines_own_switches_are_not_shots(mk, tmp_path):
    port = {"title": "A Game", "switches": ["ramp", "left_flipper"], "stock": {"modes": {"m": {"shots_off": "*"}}}}
    (tmp_path / "a.stock").write_text("mode = m\nshots_off = ramp left_flipper\n")
    got = mk.check_stock(str(tmp_path), port)
    assert len(got) == 1 and "left_flipper is one of the machine's own switches" in got[0]
