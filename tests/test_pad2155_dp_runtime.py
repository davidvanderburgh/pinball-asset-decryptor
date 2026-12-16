"""PAD-2155: custom modes on Dutch Pinball (The Big Lebowski): the dp half of the modes runtime and the Multi-boot
update's pad/vm/modes folder. Stand-ins only; the rig proof is in the ticket."""
import importlib.util
import os
import re
import sys
import types
import zipfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP_EMU = os.path.join(REPO, "tools", "dp_emu")
RUNTIME = os.path.join(REPO, "tools", "proc_modes", "padmodes_dp.py")
if DP_EMU not in sys.path:
    sys.path.insert(0, DP_EMU)
import mkdpmulti  # noqa: E402


@pytest.mark.parametrize("rel", ["tools/proc_modes/padmodes_dp.py", "tools/padvm/padvm_proc.py"])
def test_runtime_stays_python2_plain(rel):
    """Both run inside the game's own Python 2.7: no f-strings, no keyword-only syntax, no nonlocal."""
    src = open(os.path.join(REPO, rel), encoding="utf-8").read()
    compile(src, rel, "exec")
    assert not re.search(r"""(?<![\w])f["']""", src)
    assert "nonlocal " not in src
    assert not re.search(r"def \w+\([^)]*\*,", src)


def _selector(tmp_path):
    sd = tmp_path / "sel"
    sd.mkdir()
    for n in ("dpselect", "dpprocsw", "padselect.sh", "font.ttf", "padvm_py.so"):
        (sd / n).write_bytes(b"x")
    return str(sd)


def _menu(tmp_path, **kw):
    a = types.SimpleNamespace(selector_dir=_selector(tmp_path), video_mode=None, modes=None)
    for k, v in kw.items():
        setattr(a, k, v)
    out = tmp_path / "u.zip"
    with zipfile.ZipFile(str(out), "w") as z:
        mkdpmulti._write_menu(z, "V", a, "conf", "builds", {}, None, None)
    with zipfile.ZipFile(str(out)) as z:
        return set(z.namelist())


def test_modes_folder_and_runtime_in_pad_vm(tmp_path):
    md = tmp_path / "modes"
    md.mkdir()
    (md / "dudetest.mode").write_text("name = Dude Test\nstart = leftJet\n")
    (md / "title.cfg").write_text("title = The Big Lebowski\n")
    (md / "padmodes.log").write_text("old run")
    names = _menu(tmp_path, modes=str(md))
    assert "V/pad/padvm_py.so" in names
    for n, _src in mkdpmulti.MODES_RUNTIME:
        assert "V/pad/vm/" + n in names
    assert {"V/pad/vm/modes/dudetest.mode", "V/pad/vm/modes/title.cfg"} <= names
    assert "V/pad/vm/modes/padmodes.log" not in names
    # a menu rewrite keeps pad/vm/ (and so pad/vm/modes/) from the old update
    assert re.match(r"^%s(b\d+|vm)/" % re.escape("V/pad/"), "V/pad/vm/modes/dudetest.mode")


def test_no_modes_no_vm(tmp_path):
    names = _menu(tmp_path)
    assert not any(n.startswith("V/pad/vm/") for n in names)


def test_modes_folder_without_a_mode_refused(tmp_path):
    md = tmp_path / "empty"
    md.mkdir()
    with pytest.raises(mkdpmulti.Refused):
        _menu(tmp_path, modes=str(md))


def test_score_goes_through_the_games_score_call(monkeypatch, tmp_path):
    """DpGame.score builds a game.scoring.ScoringEntry and calls the game's own score(); the display size is
    dp.Display.instance.size."""
    dp = types.ModuleType("dp")
    dp.Display = types.SimpleNamespace(instance=types.SimpleNamespace(size=(1366, 512)))
    gs = types.ModuleType("game.scoring")

    class ScoringEntry(object):
        def __init__(self, name, score, category=None, type=None):
            self.name, self.score, self.category, self.type = name, score, category, type

    class Scoring(object):
        SPINNER = ScoringEntry("spinner", 10, "cat", "typ")
    gs.ScoringEntry, gs.Scoring = ScoringEntry, Scoring
    game = types.ModuleType("game")
    game.scoring = gs
    for k, v in (("dp", dp), ("game", game), ("game.scoring", gs)):
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("padmodes_dp_t2155", RUNTIME)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    got = []

    class Main(object):
        def score(self, entry):
            got.append(entry)
    g = m.DpGame(Main())
    g.score(25000)
    assert len(got) == 1 and isinstance(got[0], ScoringEntry)
    assert (got[0].score, got[0].category, got[0].type) == (25000, "cat", "typ")
    assert m._display_size(Main()) == (1366, 512)


def test_nested_stock_only_folder_rides_in_pad_vm(tmp_path):
    md = tmp_path / "modes"
    (md / "sounds").mkdir(parents=True)
    (md / "bowl.stock").write_text("mode = Bowling\npoints_x = 2\n")
    (md / "sounds" / "dude.wav").write_bytes(b"RIFF")
    (md / "sounds" / "run.json").write_text("{}")
    names = _menu(tmp_path, modes=str(md))
    assert {"V/pad/vm/modes/bowl.stock", "V/pad/vm/modes/sounds/dude.wav"} <= names
    assert "V/pad/vm/modes/sounds/run.json" not in names


def _prepare():
    spec = importlib.util.spec_from_file_location("pad_dp_prepare_t2155", os.path.join(DP_EMU, "prepare.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_each_run_fills_its_own_partial_build(tmp_path, monkeypatch):
    P = _prepare()
    out = str(tmp_path / "TBL_v10")
    dead = tmp_path / "TBL_v10.partial.999999999"
    older = tmp_path / "TBL_v10.partial"              # an older prepare.py at work: not ours to take
    other = tmp_path / "TBL_v10.partial.1"            # pid 1 is alive
    for d in (dead, older, other):
        d.mkdir()
    monkeypatch.setattr(P.os.path, "exists",
                        lambda p, _e=os.path.exists: str(p) == "/proc/1" or (not str(p).startswith("/proc/") and _e(p)))
    part = P.partial_dir(out)
    assert part == "%s.partial.%d" % (out, os.getpid())
    assert not dead.exists() and older.exists() and other.exists()
    assert 'rm -rf "$DP_CACHE"/*.partial' in open(os.path.join(DP_EMU, "cancel.sh")).read()


def test_emulate_dp_passes_the_try_it_modes():
    src = open(os.path.join(REPO, "pinball_decryptor", "webui", "tabs", "emulate_dp.py"), encoding="utf-8").read()
    assert '"PADMODES_DIR=%s" % _rig.wsl_path(modes)' in src and "launch_file = launch_update" in src
    sh = open(os.path.join(DP_EMU, "run_game.sh"), encoding="utf-8").read()
    assert "PADMODES_DIR" in sh and "PADMODES_PORT" in sh


def test_levels_keys_reach_the_proc_runtime():
    spec = importlib.util.spec_from_file_location(
        "pad_mkspk_t2155", os.path.join(REPO, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    for maker in ("ap", "dp"):
        port = {"title": "T", "engine": "proc", "maker": maker}
        assert not set(mk.LEVEL_KEYS) & mk.keys_not_here(port), maker


def _pm_runtime():
    spec = importlib.util.spec_from_file_location(
        "pad_padmodes_proc_dp_t2155", os.path.join(REPO, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_stock_on_dps_main_score_and_mode(monkeypatch, tmp_path):
    """The Big Lebowski's modes score with Main.score(ScoringEntry) (shared constants): a .stock mode's award is a
    new entry with the new points, the game's own entry untouched; shots_off holds a switch back from dp's Mode."""
    pm = _pm_runtime()
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))

    class Entry(object):
        def __init__(self, name, score):
            self.name, self.score = name, score
    SLING = Entry("sling", 10)

    class Mode(object):                              # dp.mode.Mode's handle_event(self, event)
        def handle_event(self, event):
            self.heard.append(event.value)
            return True

    class Main(object):
        def __init__(self):
            self.total = 0
            self.switches = {9: types.SimpleNamespace(name="leftSling")}

        def score(self, entry):
            self.total += entry.score

    class GeneralGameplay(Mode):
        def __init__(self, main):
            self.main, self.heard = main, []

        def sling(self):
            self.main.score(SLING)

    class Mystery(GeneralGameplay):
        pass
    orig = (Main.score, Mode.handle_event)
    (tmp_path / "gg.stock").write_text("mode = GeneralGameplay\npoints_x = 3\n")
    (tmp_path / "my.stock").write_text("mode = Mystery\nshots_off = leftSling\n")
    try:
        main = Main()
        pm.install_stock(main, pm.load_stock(str(tmp_path)), base=Mode, score_on=(Main, "score"),
                         entry=(lambda e: e.score, lambda e, n: Entry(e.name, n)))
        GeneralGameplay(main).sling()
        assert main.total == 30 and SLING.score == 10          # x3, and the game's own entry is as it was
        Mystery(main).sling()
        assert main.total == 40                                # Mystery has no points change
        ev = types.SimpleNamespace(value=9)
        my, gg = Mystery(main), GeneralGameplay(main)
        assert my.handle_event(ev) is False and my.heard == []
        assert gg.handle_event(ev) is True and gg.heard == [9]
        assert "STOCK GeneralGameplay: award 30 (the game's 10)" in (tmp_path / "padmodes.log").read_text()
    finally:
        Main.score, Mode.handle_event = orig


def _mk():
    spec = importlib.util.spec_from_file_location("pad_mkprocmodes_dp_t2155",
                                                  os.path.join(REPO, "tools", "proc_modes", "mkprocmodes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TBL = "big_lebowski-1.15"


def test_tbl_port_and_starter_modes():
    mk = _mk()
    port = mk.load_port(TBL)
    assert port["maker"] == "dp" and port["load"] == "padvm" and port["points_scale"] == 1
    assert port["version_match"] == ["TBL-v1.15.zip"] and port["display"] == [272, 102]
    assert {"spinner", "leftJet", "leftSling"} <= set(port["switches"]) and "bowling_strike1" in port["sounds"]
    assert {"GeneralGameplay", "Mystery"} <= set(port["game_modes"])
    modes, problems = mk.check(os.path.join(REPO, "tools", "proc_modes", "examples", TBL), port)
    assert problems == [] and [m["name"] for m in modes] == ["Strike Rush", "Sling Spree"]


def test_build_dp_makes_the_multiboot_folder(tmp_path):
    mk = _mk()
    port = mk.load_port(TBL)
    src = tmp_path / "src"
    src.mkdir()
    ex = os.path.join(REPO, "tools", "proc_modes", "examples", TBL)
    for n in os.listdir(ex):
        (src / n).write_bytes(open(os.path.join(ex, n), "rb").read())
    (src / "gg.stock").write_text("mode = GeneralGameplay\npoints_x = 2\n")
    out = tmp_path / "TBL-v1.15 modes"
    (out).mkdir()
    (out / "stale.mode").write_text("name = Old\n")
    said = []
    mk.build_dp(str(tmp_path / "TBL-v1.10.zip"), str(src), str(out), port, log=said.append)
    got = sorted(os.listdir(str(out)))
    assert {"1_strike_rush.mode", "2_sling_spree.mode", "title.cfg", "gg.stock"} <= set(got)
    assert "stale.mode" not in got
    assert any("not the update the report was made on" in s for s in said)
    # the folder is what Multi-boot's Custom modes row takes
    names = _menu(tmp_path, modes=str(out))
    assert "V/pad/vm/modes/1_strike_rush.mode" in names and "V/pad/vm/modes/gg.stock" in names


def test_machine_sim_checks_a_modes_card():
    """The machine sim tells a card with custom modes from one with a video mode: a modes-only pad/vm
    is not held to the video mode's checks, and its modes must join the game from the card's own folder."""
    sim = open(os.path.join(DP_EMU, "machine_sim.sh"), encoding="utf-8").read()
    assert 'if ls "$G/$V/pad/vm/"*.vmcfg' in sim
    assert 'if [ -d "$G/$V/pad/vm/modes" ]' in sim
    assert "PadModes joined" in sim and 'custom mode(s) from $G/$V/pad/vm/modes' in sim
    rt = open(RUNTIME, encoding="utf-8").read()
    assert "PadModes joined %s: %d custom mode(s)" in rt
