"""PAD-2688: light by light patterns (PAD-2683) in the light shows of Jersey Jack, Spooky, Barrels of Fun and Pinball
Brothers games.

Each maker's player reads the pattern itself, so all four (lightshow.h, lightshow.py, PadLights.cs, lightshow.gd) play the
same shows here and must agree with each other and with the page's preview, color for color."""
import base64
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

from pinball_decryptor.core import title_modes as TM
from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_patterns as CP
from pinball_decryptor.plugins.stern import cab_rec as CR
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.webui.tabs import lights_patterns as LP
from tests import test_pad2139_maker_lights as M
from tests import test_stern_block_modes as T
from tests.test_pad2039_spooky_blocks import _godot
from tests.test_pad2676_show_files import world  # noqa: F401 - a fixture
from tests.test_pad2683_light_frames import _js, _node_run, _noise

LIGHTS = ML.layout(M._GODFATHER_LIKE)               # a cabinet with rails, and a backbox with two rows
LI = len(LIGHTS)
TIMES = [0, 24, 25, 299, 300, 399, 400, 520, 575, 700, 1299, 1300, 1301, 2600]
OTHER = [{"name": "X %d" % i, "lane": 0, "side": -1 if i < 6 else 1, "u": i % 6 * 199} for i in range(12)]     # no backbox


def _rec(name, ms=1000, start=0, again=False, blend=0):
    return dict(fx="rec", ms=ms, rec=name, again=again, blend=blend, **{"from": start})


def _pattern(folder, name, places, n, seed):
    li = len(places)
    raw = _noise(li * 3 * n, seed)
    CR.save(folder, name, "", places, CR.pack(25, li, [raw[f * li * 3:(f + 1) * li * 3] for f in range(n)]), CR.PATTERN)


def _title(folder):
    """A title's folder: a pattern of its own cabinet, one of another cabinet, one that is damaged, one that is gone."""
    folder = str(folder)
    _pattern(folder, "Own", LIGHTS, 7, 1)
    _pattern(folder, "Not played", LIGHTS, 2, 5)
    _pattern(folder, "From elsewhere", OTHER, 40, 2)
    _pattern(folder, "Damaged", LIGHTS, 3, 3)
    with open(CR.find(folder, "Damaged")["file"], "r+b") as f:
        f.truncate(CR.HEAD + 11)
    solid = CS.step("solid", 300, "#20ff80")
    shows = []
    for i, st in enumerate([_rec("Own"), _rec("Own", again=True), _rec("Own", start=60, again=True, blend=200),
                            _rec("From elsewhere", start=130), _rec("From elsewhere", 700, 900, True, 400), _rec("Damaged"),
                            _rec("Gone", blend=100)]):
        steps = [solid, st, dict(solid, blend=250)]
        shows.append(dict(name="Show %d" % i, loop=bool(i % 2), song="song_%d" % i, blades=steps, speakers=steps[1:]))
    ML.save(folder, LIGHTS, shows)
    return folder, shows


# ---- the players ------------------------------------------------------------------------------------------------------------
def _python(path):
    was, M._TIMES = M._TIMES, TIMES
    try:
        return M._py_run(path)
    finally:
        M._TIMES = was


def _same(got, want):
    assert got[0] == "3 4 -1" and len(got) == len(want)
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]


def test_the_c_player_plays_a_pattern_as_the_python_one(tmp_path, monkeypatch):
    folder, shows = _title(tmp_path)
    path = ML.path(folder)
    monkeypatch.setattr(M, "_TIMES", TIMES)
    (tmp_path / "ls.c").write_text(M._c_driver(path, LI, len(shows)), encoding="utf-8")
    r = subprocess.run([T._cc(), "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-const-variable",
                        "-I", M.LS, "-o", str(tmp_path / "ls"), str(tmp_path / "ls.c")], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr, r.stderr
    got = subprocess.run([str(tmp_path / "ls")], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    _same(got, _python(path))
    assert len(set(got)) > 400                            # really the patterns' many colors


def test_the_unity_player_plays_a_pattern_as_the_python_one(tmp_path):
    mcs, mono = shutil.which("mcs"), shutil.which("mono")
    if not mcs or not mono:
        pytest.skip("no Mono here (mcs, mono): Ubuntu's mono-mcs runs this")
    folder, _shows = _title(tmp_path)
    path = ML.path(folder)
    src = (M._CS_DRIVER % ", ".join(map(str, TIMES))).replace(
        "LsCore.Parse(File.ReadAllText(a[0]), L, S);",
        "var R = new Dictionary<int, LsCore.Rec>(); LsCore.Parse(File.ReadAllText(a[0]), L, S, R); "
        "LsCore.LoadRecs(R, Path.GetDirectoryName(a[0]));")
    assert "LoadRecs" in src
    (tmp_path / "run.cs").write_text(src, encoding="utf-8")
    r = subprocess.run([mcs, "-nologo", "-d:LS_CORE_ONLY", "-out:" + str(tmp_path / "run.exe"),
                        os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "unity", "PadLights.cs"), str(tmp_path / "run.cs")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    got = subprocess.run([mono, str(tmp_path / "run.exe"), path], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    _same(got, _python(path))


GD = """extends SceneTree
func _init() -> void:
	var a := OS.get_cmdline_user_args()
	var LS = load(a[0])
	var got: Array = LS.parse(FileAccess.get_file_as_string(a[1]))
	LS.rec_load(got[2], a[1])
	var out := PackedStringArray()
	for s in got[1]:
		for t in [%s]:
			out.append("1" if LS.done(s, t) else "0")
			for k in got[0].size():
				var c: int = LS.show_colour(got[0], s, k, t)
				out.append("game" if c < 0 else "%%06x" %% c)
	var f := FileAccess.open(a[2], FileAccess.WRITE)
	f.store_string("\\n".join(out))
	f.close()
	quit(0)
"""


def test_the_godot_player_plays_a_pattern_as_the_python_one(tmp_path):
    g = _godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    run, path = g
    (tmp_path / "title").mkdir()
    folder, _shows = _title(tmp_path / "title")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.godot").write_text("")
    (proj / "run.gd").write_text(GD % ", ".join(map(str, TIMES)), encoding="utf-8", newline="\n")
    r = run(["--headless", "--path", path(str(proj)), "--script", path(str(proj / "run.gd")), "--",
             path(os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "godot", "lightshow.gd")), path(ML.path(folder)),
             path(str(tmp_path / "out.txt"))])
    assert (tmp_path / "out.txt").exists(), r.stdout + r.stderr
    _same(["3 4 -1"] + (tmp_path / "out.txt").read_text().split("\n"), _python(ML.path(folder)))


@pytest.mark.parametrize("name, start, again", [("Own", 0, False), ("Own", 60, True), ("From elsewhere", 130, False),
                                                ("From elsewhere", 900, True)])
def test_the_player_shows_what_the_preview_shows(tmp_path, name, start, again):
    folder, _shows = _title(tmp_path)
    ML.save(folder, LIGHTS, [dict(name="S", loop=False, song="", blades=[_rec(name, 1000, start, again)],
                                  speakers=[_rec(name, 1000, start, again)])])
    lights, shows = M.PY.load(ML.path(folder))
    at = [0, 24, 25, 170, 400, 999]
    got = ["%06x" % M.PY.show_colour(lights, shows[0], k, t) for t in at for k in range(LI)]
    r = CR.find(folder, name)
    with open(r["file"], "rb") as f:
        data = f.read()
    want = _node_run(tmp_path, "\n".join([
        _js("cabfx.js"), "const px = Uint8Array.from(%s), rec = %s;" % (json.dumps(list(data[CR.HEAD:])), json.dumps(
            {"period": r["period"], "frames": r["frames"], "lights": r["lights"], "map": CR.source_map(r["places"], LIGHTS)})),
        "const st = compileStep(%s);" % json.dumps(_rec(name, 1000, start, again)),
        "for (const t of %s) for (let k = 0; k < %d; k++) console.log(recColour(st, k, t, rec, px).toString(16).padStart(6, '0'));"
        % (json.dumps(at), LI)]))
    assert got == want and len(set(got)) > 20


# ---- the file ---------------------------------------------------------------------------------------------------------------
def test_the_steps_come_back_as_they_were_and_lines_stay_short(tmp_path):
    folder, shows = _title(tmp_path)
    got = ML.load(folder)
    keys = ("fx", "ms", "rec", "from", "again", "blend")
    want = [CS.norm_show(s)["blades"][1] for s in shows]
    assert [{k: s["blades"][1].get(k) for k in keys} for s in got] == [{k: w.get(k) for k in keys} for w in want]
    big = [dict(LIGHTS[0], name="x%d" % i) for i in range(900)]
    _pattern(folder, "Big", list(reversed(big)), 1, 4)
    ML.save(folder, big, [dict(name="S", loop=False, song="", blades=[_rec("Big")], speakers=[])])
    with open(ML.path(folder), encoding="utf-8") as f:
        lines = f.read().split("\n")
    assert any(x.startswith("recmap ") for x in lines) and max(map(len, lines)) < 500       # lightshow.h reads 512 a line


def test_a_pattern_of_the_same_cabinet_plays_light_for_light():
    assert CR.source_map([CR.place(x) for x in LIGHTS], LIGHTS) == list(range(LI))


def test_a_pattern_of_another_cabinet_keeps_its_rows_apart():
    a = ML.layout(["lp_backpanel_%d" % i for i in range(1, 11)] + ["lp_marquee_row_10_%02d" % i for i in range(1, 6)])
    b = ML.layout(["LED_BACKBOARD_%d" % i for i in range(1, 21)] + ["led_topper_%d" % i for i in range(1, 11)])
    if len({x["v"] for x in a}) < 2 or len({x["v"] for x in b}) < 2:
        pytest.fail("both should have two rows: %s %s" % (CP.strips(a), CP.strips(b)))
    got = CR.source_map([CR.place(x) for x in a], b)
    assert -1 not in got
    assert {(a[i]["v"], x["v"]) for i, x in zip(got, b)} == {(0, 0), (999, 999)}
    assert CR.source_map([CR.place(x) for x in a], b[:20])[0] != CR.source_map([CR.place(x) for x in a], b[:20])[-1]


TITLES = [("jjp", "GunsNRoses-v03.03"), ("jjp", "EltonJohn-v02.03"), ("jjp", "ToyStory-v02.04"), ("pb", "predator-1.0"),
          ("pb", "alien-4.1"), ("bof", "dune-2026.11.10"), ("spooky", "beetlejuice-2026.09.15.11")]


@pytest.mark.parametrize("mk, label", TITLES)
def test_every_row_of_a_title_has_a_name_and_every_light_one_place(mk, label):
    lights = ML.layout(ML.maker_module(mk).load_port(label)["lamps"])
    rows = CP.strips(lights)
    assert sorted(i for r in rows for i in r["idx"]) == list(range(len(lights))) and lights
    assert len({r["key"] for r in rows}) == len({r["label"] for r in rows}) == len(rows)
    said = "\n".join(CW._pattern_words(lights, True))
    assert all('"%s": 1 to %d' % (r["key"], len(r["idx"])) in said for r in rows) and "lade" not in said


def test_a_project_goes_to_another_title_with_its_patterns(tmp_path, monkeypatch):
    folder, _shows = _title(tmp_path)
    monkeypatch.setattr(TM.staged_modes, "staged", lambda mod, label: False)
    os.remove(CR.find(folder, "Not played")["file"][:-3] + "json")
    got = TM.files_of(types.SimpleNamespace(folder=folder, mod=None, label="x"))
    assert not any("Not played" in n for n in got)                            # half a pattern stays
    assert "lights.show" in got and {"cab_rec/Own.bin", "cab_rec/Own.json"} <= set(got)


# ---- on the machine -----------------------------------------------------------------------------------------------------
def test_a_build_takes_the_patterns_a_show_plays_and_no_others(tmp_path):
    folder, _shows = _title(tmp_path)
    sys.path.insert(0, os.path.join(M.ROOT, "tools", "jjp_emu"))
    import mkjjpmodes as MJ
    want = {"cab_rec/Own.bin", "cab_rec/From elsewhere.bin", "cab_rec/Damaged.bin"}
    assert {n for n, _p in MJ.light_files(folder)} == want
    assert want <= {n.replace("\\", "/") for n, _p in MJ.folder_files(folder)}
    with open(ML.path(folder), "a", encoding="utf-8") as f:
        f.write("rec 9 ../../evil\nrec 8\n")
    assert {n for n, _p in MJ.light_files(folder)} == want
    assert MJ.light_files(str(tmp_path / "none")) == []


# ---- the page's calls ---------------------------------------------------------------------------------------------------
@pytest.fixture(params=["jjp", "spooky", "bof", "pb"])
def tab(world, request):                                                                            # noqa: F811
    t = world.tab("P", "title", request.param, LIGHTS)
    t.set(lights=LIGHTS, rows=CP.strips(LIGHTS), songs=[], recs=[])
    return t


def _on_disk(t):
    with open(ML.path(t._project), encoding="utf-8") as f:
        return f.read()


def test_a_pattern_is_made_played_renamed_and_deleted_on_every_maker(tab):
    assert tab.new_pattern("Wave", 100) == {"ok": True, "problem": "", "name": "Wave", "show": -1}
    px = _noise(LI * 3 * 4, 8)
    assert tab.save_pattern("Wave", base64.b64encode(px).decode(), 25, True)["ok"]
    assert tab.from_rec("Wave") == 0
    assert "rec 0 Wave.bin" in _on_disk(tab) and "recmap" not in _on_disk(tab)
    lights, shows = M.PY.load(ML.path(tab._project))
    assert ["%06x" % M.PY.show_colour(lights, shows[0], k, 30) for k in range(LI)] == [
        px[(LI + k) * 3:][:3].hex() for k in range(LI)]
    assert tab.cut_pattern("Wave", 25, 75, "Bit")["name"] == "Bit"
    assert tab.rename_pattern("Wave", "Ocean")["ok"] and "rec 0 Ocean.bin" in _on_disk(tab)
    assert [(r["name"], r["shows"]) for r in tab._recs()] == [("Bit", 0), ("Ocean", 1)]
    assert tab.delete_rec("Ocean") and tab._shows[0]["blades"][0]["rec"] == "Ocean"      # the page says it is gone
    assert "no longer has" in tab._rec_problems(tab._shows[0])[0]


def test_a_pattern_of_another_cabinet_saved_over_no_longer_needs_a_map(tab):
    _pattern(tab._project, "Guest", OTHER, 3, 6)
    tab.from_rec("Guest")
    assert "recmap 0" in _on_disk(tab)
    assert tab.save_pattern("Guest", base64.b64encode(_noise(LI * 3 * 2)).decode(), 25, True)["ok"]
    assert "recmap" not in _on_disk(tab)


def test_the_games_own_show_and_recording_stay_sterns(tab):
    assert tab.stock_pattern(7) == {"ok": False, "problem": LP.NO_STOCK, "name": "", "show": -1}
    assert tab.record(5) is False


def test_a_stern_games_file_brings_its_patterns(world):                                              # noqa: F811
    from tests.test_pad2676_show_files import _full
    _full(world).save_file()
    b = world.tab("B", "title", "pb", LIGHTS)
    b.set(lights=LIGHTS)
    assert b.load_file() == 0
    assert [s["name"] for s in ML.load(b._project)] == ["Circles é", "Added", "Bond"]
    assert CR.find(b._project, "Bond") and "rec 0 Bond.bin" in _on_disk(b) and "Kashmir" in world.said[0]


def test_an_ai_writes_a_pattern_for_a_makers_cabinet(tab, monkeypatch):
    tab._shows = [CS.norm_show({"name": "Mine", "blades": [CS.step("solid", 500)], "speakers": []})]
    said = tab.ai_brief(0, "a red dot")
    row = next(r for r in CP.strips(LIGHTS) if r["lane"] == 0)
    assert "- rec: plays" in said and '"%s": 1 to %d' % (row["key"], len(row["idx"])) in said
    words = ML.lane_words(tab._maker())
    text = json.dumps({"name": "Mine", "patterns": {"Dot": {"frames": [{"ms": 100, row["key"]: {"2": "#ff0000"}}]}},
                       "cabinet": [{"at": "0:00.000", "pattern": "rec", "recording": "Dot"}, {"at": "0:00.100", "pattern": "solid", "color": "#0000ff"}]})
    got = tab.ai_apply(0, text, "replace")
    assert got["ok"], (got, words)
    r = CR.find(tab._project, "Dot")
    with open(r["file"], "rb") as f:
        px = f.read()[CR.HEAD:]
    lit = {k for k in range(LI) if px[k * 3:][:3] != bytes(3)}
    assert lit == {row["idx"][1]} and "rec 0 Dot.bin" in _on_disk(tab)
    assert '"Dot": {"frames"' in tab.ai_brief(0, "more")             # and it can change it later
