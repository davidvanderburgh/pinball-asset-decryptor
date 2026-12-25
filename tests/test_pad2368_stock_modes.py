"""PAD-2368: .stock files (the game's own modes, changed) off JJP and P-ROC: said when unused, checked where used."""
import glob
import importlib.util
import json
import os
import struct
import zipfile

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


# ---------------------------------------------------------------- Pinball Brothers: the lines its runtime reads
PB = [p for p in PORTS if "pb_modes" in p]


def _pb():
    p = os.path.join(ROOT, "tools", "pb_modes", "mkpbmodes.py")
    spec = importlib.util.spec_from_file_location("mkpb2368", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("path", PB, ids=[os.path.basename(p)[:-5] for p in PB])
def test_pinball_brothers_gets_a_place_for_every_change(path, tmp_path):
    pb, port = _pb(), _port(path)
    can, calls = port["stock"]["modes"], port["stock"]["calls"]
    assert pb.stock_lines(str(tmp_path), port) == []                  # no .stock files: nothing of the game is touched
    for name, e in can.items():
        for f in tmp_path.glob("*.stock"):
            f.unlink()
        text = "mode = %s\n" % name
        if e.get("points"):
            text += "points_x = 1.5\n"
        if e.get("shots_off"):
            text += "shots_off = %s\n" % ", ".join(e["shots_off"])
        (tmp_path / "a.stock").write_text(text)
        lines = pb.stock_lines(str(tmp_path), port)
        assert lines[0] == "own 0 -1 %d %s" % (1500 if e.get("points") else 0, name)
        assert any(ln.startswith("own_call 0 ") for ln in lines) == bool(e.get("points"))
        assert any(ln.startswith("own_award %s " % calls["last"]) for ln in lines) == bool(e.get("points"))
        gates = [ln.split() for ln in lines if ln.startswith("own_gate 0 ")]
        sets = {ln.split()[1] for ln in lines if ln.startswith("own_set ")}
        for w in e.get("shots_off") or ():                            # each switch is stopped at its own call or by note
            n = str(port["switch_ids"][w])
            assert any(g[2] == n for g in gates) or (n in sets and any(g[2] == "-1" for g in gates)), (name, w)


def test_pinball_brothers_fixed_points_win(tmp_path):
    pb, port = _pb(), _port(PB[0])
    name = next(n for n, e in port["stock"]["modes"].items() if e.get("points"))
    (tmp_path / "a.stock").write_text("mode = %s\npoints = 1,000,000\n" % name)
    assert pb.stock_lines(str(tmp_path), port)[0] == "own 0 1000000 0 %s" % name


# ------------------------------------------------------------------ Spooky's pinHeck games
PINHECK = {"JET_V004": ("Jetsons_Code.zip", "jetsons-V004"), "DOM_V006": ("DOM_v6.zip", "dominos-V006"),
           "RZO_V026": ("rzupdate_V26.zip", "rob_zombie-V026")}
SPOOKY_IMAGES = os.environ.get("PAD_SPOOKY_IMAGES", "D:/Pinball/images/Spooky")


def _pinheck_port(stem):
    return _port(os.path.join(ROOT, "tools", "spooky_emu", "modes", "ports", PINHECK[stem][1] + ".json"))


def _pinheck_prg(stem, tmp_path):
    z = os.path.join(SPOOKY_IMAGES, PINHECK[stem][0])
    if not os.path.isfile(z):
        pytest.skip("%s is not on this machine" % z)
    with zipfile.ZipFile(z) as f:
        name = next(n for n in f.namelist() if n.upper().endswith(stem + ".PRG"))
        p = tmp_path / (stem + ".PRG")
        p.write_bytes(f.read(name))
    return str(p)


@pytest.fixture
def _quiet_unicorn():
    """Unicorn's own handled faults are not test crashes: no trace of them on the console."""
    import faulthandler
    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable()


def _run_mips(code, at, start, stop, a0, a1=0):
    """(a0, a1, ra) when the code at *start* reaches *stop*."""
    uc = pytest.importorskip("unicorn")
    from unicorn import mips_const as M
    mu = uc.Uc(uc.UC_ARCH_MIPS, uc.UC_MODE_MIPS32 | uc.UC_MODE_LITTLE_ENDIAN)
    mu.mem_map(at & 0x1FFFF000, 0x100000)
    mu.mem_write(at & 0x1FFFFFFF, code)
    mu.reg_write(M.UC_MIPS_REG_4, a0)
    mu.reg_write(M.UC_MIPS_REG_5, a1)
    mu.emu_start(start, stop, count=60)
    pc = mu.reg_read(M.UC_MIPS_REG_PC) & 0xFFFFFFFF
    assert pc == stop, "%X" % pc
    return tuple(mu.reg_read(r) & 0xFFFFFFFF for r in (M.UC_MIPS_REG_4, M.UC_MIPS_REG_5, M.UC_MIPS_REG_31))


@pytest.mark.parametrize("points,x,exact,award,gives", [
    (None, 2.0, False, 25000, 50000), (None, 0.5, False, 2500, 1250), (None, 1.5, False, 1510, 2260),
    (None, 0.001, False, 500, 10), (None, 200.0, False, 10000000, 2000000000), (None, 3.0, False, 0, 0),
    (75000, None, False, 1000000, 75000), (2000000000, None, True, 10, 2000000000), (55, None, False, 500, 50),
    (3, None, False, 500, 10), (75000, None, True, 0, 0)])
def test_a_pinheck_award_is_worked_out_anew(mk, _quiet_unicorn, points, x, exact, award, gives):
    base, add = 0x9D000000, 0x9D002000
    words = mk.ph().S.stub(add, points, x, exact)
    a0, a1, _ra = _run_mips(struct.pack("<%dI" % len(words), *words), base, base, add, award, 1)
    assert (a0, a1) == (gives, 0 if exact else 1)


@pytest.mark.parametrize("stem", sorted(PINHECK))
def test_every_award_of_every_pinheck_mode_goes_through_the_change(mk, _quiet_unicorn, stem, tmp_path):
    """Each AddScore call the port names, run in the built program: it reaches AddScore with the new award."""
    prg, port, ph = _pinheck_prg(stem, tmp_path), _pinheck_port(stem), mk.ph()
    add = ph.H.HOOKS[stem]["add_score"]
    assert port["stock"] == ph.S.block(stem)
    d = tmp_path / "modes"
    d.mkdir()
    for m in port["stock"]["modes"]:
        (d / (m + ".stock")).write_text("mode = %s\npoints_x = 2\n" % m)
    out = mk.build_prg(prg, str(d), port)
    with open(prg, "rb") as f:
        stock = f.read()
    assert ph.stock_of(out) == stock
    n = 0
    for sites in ph.S.SITES[stem].values():
        for a in sites:
            # the call alone, with an empty delay slot: what the handler puts in a0 there is its own business
            code = bytearray(out)
            struct.pack_into("<I", code, a + 4, 0)
            assert _run_mips(bytes(code), 0x9D000000, 0x9D000000 + a, add, 5000)[0] == 10000, "%X" % a
            n += 1
    assert n >= 20
    (d / "off").write_text("")
    assert mk.stock_points(str(d), port) == []


@pytest.mark.parametrize("stem", sorted(PINHECK))
def test_a_pinheck_stock_file_is_checked(mk, stem, tmp_path):
    port = _pinheck_port(stem)
    f = tmp_path / "a.stock"
    f.write_text("mode = skill_shot\npoints_x = 201\n")
    assert "the most is 200" in " ".join(mk.check_stock(str(tmp_path), port))
    f.write_text("mode = skill_shot\npoints = 2,000,000,001\n")
    assert "the most is 2000000000" in " ".join(mk.check_stock(str(tmp_path), port))
    f.write_text("mode = skill_shot\nshots_off = %s\n" % sorted(port["switches"])[0])
    assert "PAD can't take a switch away from it" in " ".join(mk.check_stock(str(tmp_path), port))
    f.write_text("mode = skill_shot\npoints = 75,000\n")
    assert mk.check_stock(str(tmp_path), port) == []
    assert mk.stock_points(str(tmp_path), port) == [("skill_shot", 75000, None)]
