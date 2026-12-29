"""PAD-2675: the left and right speaker (or blade) with steps of their own in an expression light show.

silentcorp_co: "currently you cannot run each speaker lights independently, for example: I cannot do circular pattern
clockwise on one and counter clockwise on the other". A lane split into its two sides goes through the project, the
card's files, every runtime's player, the page's preview and Write with AI; a show with no split lane is written as it
always was."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from tests import test_pad2139_maker_lights as M
from tests import test_stern_block_modes as T
from tests.test_pad2625_show_words import BASE, LIGHTS, _ans, tab  # noqa: F401  (tab: a fixture)
from tests.test_pad646_light_shows import _node_run

PY = M.PY
UP = dict(fx="chase_up", ms=2000, a="#ff0000", b="#000020", rate=100, blend=0)
DOWN = dict(UP, fx="chase_down")
GODOT = next((g for g in map(shutil.which, ("godot4", "godot")) if g), None)


def _split(**kw):
    return CS.norm_show(dict(dict(name="Apart", slot=1, blades=[UP], speakers=[UP], speakers_r=[DOWN]), **kw))


# ---- the show and the card's file -----------------------------------------------------------------------------------
def test_a_show_with_no_split_lane_is_written_as_before():
    s = CS.norm_show(dict(name="Plain", slot=1, blades=[UP], speakers=[DOWN]))
    assert set(s) == {"name", "slot", "loop", "blades", "speakers"} and CS.lanes_of(s) == CS.LANES
    assert CS.cfg_text([s], {1: [77]}, only=False)[0].splitlines()[1:] == [
        "show 77 0 Plain", "blades chase_up 2000 0xff0000 0x000020 100 0",
        "speakers chase_down 2000 0xff0000 0x000020 100 0"]
    assert "split" not in ML.text(ML.layout(M._GODFATHER_LIKE), M._shows())


def test_a_split_lane_is_kept_and_written_for_the_runtime():
    s = _split()
    assert CS.lanes_of(s) == ("blades", "speakers", "speakers_r")
    assert CS.norm_show(json.loads(json.dumps(s))) == s
    assert CS.cfg_text([s], {1: [77]}, only=False)[0].splitlines()[1:] == [
        "show 77 0 Apart", "split speakers", "blades chase_up 2000 0xff0000 0x000020 100 0",
        "speakers chase_up 2000 0xff0000 0x000020 100 0", "speakers_r chase_down 2000 0xff0000 0x000020 100 0"]


def test_every_check_of_a_show_looks_at_the_right_side_too():
    only_right = CS.norm_show(dict(name="R", slot=1, speakers_r=[dict(DOWN, ms=9000)]))
    assert CS.length_ms(only_right) == 9000 and CS.problems(only_right) == []
    assert CS.cfg_text([only_right], {1: [77]}, only=False)[1] == []
    assert CS.problems(CS.norm_show(dict(name="R", slot=1, speakers_r=[]))) == \
        ["It has no steps: the game's own show plays."]
    rec = _split(speakers_r=[dict(fx=CS.REC, ms=500, rec="Take 1")])
    assert CS.recs_of(rec) == ["Take 1"]
    assert CS.uses_game(_split(blades_r=[CS.game_step(5, 500)]))
    assert CS.cfg_text([rec], {1: [77]}, only=False)[1] == ["Apart"]      # the recording is not in the project


def test_the_runtime_keeps_the_right_sides_steps_in_lanes_two_and_three():
    rt = M._read(os.path.join(M.SDK, "pad_mode_runtime.c"))
    tick = rt[rt.index("static void cabs_tick(void)"):]
    assert "right = cab_side[k] > 0 && c->split[cab_lane[k]]," in tick[:tick.index("\n}\n")]
    for word in ('"split "', '"blades_r "', '"speakers_r "'):
        assert "str_starts(s, %s)" % word in rt


# ---- the players against each other ---------------------------------------------------------------------------------
def _maker_file(tmp_path):
    """Four shows, one per way of splitting (songs 3 and 4 as the drivers of test_pad2139 look for)."""
    step = lambda fx, ms=1000: dict(fx=fx, ms=ms, a="#ff8040", b="#102030", rate=130, blend=300)  # noqa: E731
    shows = []
    for i, kw in enumerate((dict(speakers_r=[step("chase_down")]), dict(blades_r=[step("sweep_down", 2500)]),
                            dict(blades_r=[], speakers_r=[]),
                            dict(blades_r=[step("rainbow"), step("sweep_down")], speakers_r=[step("alternate", 1700)]),
                            {})):
        shows.append(dict(dict(name="S%d" % i, loop=bool(i % 2), song="song_%d" % i, blades=[step("chase_up")],
                               speakers=[step("solid", 700), step("chase_up")]), **kw))
    fx = [st["fx"] for s in shows for lane in CS.lanes_of(s) for st in s[lane]]
    assert set(fx) <= set(ML.FX_KEYS), set(fx) - set(ML.FX_KEYS)
    lights = ML.layout(M._GODFATHER_LIKE)
    ML.save(str(tmp_path), lights, shows)
    return lights, shows, ML.path(str(tmp_path))


def _same(want, got):
    assert len(want) == len(got)
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]


def test_the_makers_file_reads_back_with_its_split(tmp_path):
    _lights, shows, path = _maker_file(tmp_path)
    got = ML.load(str(tmp_path))
    assert [CS.lanes_of(s) for s in got] == [CS.lanes_of(s) for s in shows]
    assert [[len(s[k]) for k in CS.lanes_of(s)] for s in got] == [[len(s[k]) for k in CS.lanes_of(s)] for s in shows]
    assert ML.norm_show(dict(got[0], slot=1), {1: "song_0"})["speakers_r"][0]["fx"] == "chase_down"


def test_a_split_lights_only_its_own_side(tmp_path):
    lights, _shows, path = _maker_file(tmp_path)
    L, S = PY.load(path)
    split, plain = S[1], S[4]                                                 # the cabinet's right strip apart
    differ = {(x["lane"], x["side"]) for k, x in enumerate(lights) for t in range(0, 1000, 50)
              if PY.show_colour(L, split, k, t) != PY.show_colour(L, plain, k, t)}
    assert differ == {(0, 1)}
    left = [k for k, x in enumerate(lights) if x["side"] <= 0]              # one ring alone goes with the left
    right = [k for k, x in enumerate(lights) if x["side"] > 0]
    assert all(PY.show_colour(L, S[2], k, 10) is None for k in right)         # no steps there: the game's lights
    assert all(PY.show_colour(L, S[2], k, 10) is not None for k in left)
    assert not PY.done(S[0], 1699) and PY.done(S[0], 1700)


def test_the_c_player_paints_a_split_show_like_the_python_one(tmp_path):
    lights, shows, path = _maker_file(tmp_path)
    (tmp_path / "ls.c").write_text(M._c_driver(path, len(lights), len(shows)), encoding="utf-8")
    r = subprocess.run([T._cc(), "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-const-variable",
                        "-I", M.LS, "-o", str(tmp_path / "ls"), str(tmp_path / "ls.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "ls")], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    _same(M._py_run(path), out)


@pytest.mark.skipif(not (shutil.which("mcs") and shutil.which("mono")), reason="no Mono here (mcs, mono)")
def test_the_unity_player_paints_a_split_show_like_the_python_one(tmp_path):
    _lights, _shows, path = _maker_file(tmp_path)
    (tmp_path / "run.cs").write_text(M._CS_DRIVER % ", ".join(str(t) for t in M._TIMES), encoding="utf-8")
    exe = str(tmp_path / "run.exe")
    r = subprocess.run(["mcs", "-nologo", "-d:LS_CORE_ONLY", "-out:" + exe,
                        os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "unity", "PadLights.cs"),
                        str(tmp_path / "run.cs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    _same(M._py_run(path),
          subprocess.run(["mono", exe, path], capture_output=True, text=True, check=True).stdout.split("\n")[:-1])


_GD = """extends SceneTree
func _init() -> void:
	var a := OS.get_cmdline_user_args()
	var LS = load(a[0])
	var r: Array = LS.parse(FileAccess.get_file_as_string(a[1]))
	for s in r[1]:
		for t in [%s]:
			print("@1" if LS.done(s, t) else "@0")
			for k in r[0].size():
				var c: int = LS.show_colour(r[0], s, k, t)
				print("@game" if c < 0 else "@%%06x" %% c)
	quit(0)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux") or not GODOT, reason="a Godot 4 on Linux")
def test_the_godot_player_paints_a_split_show_like_the_python_one(tmp_path):
    _lights, _shows, path = _maker_file(tmp_path)
    (tmp_path / "run.gd").write_text(_GD % ", ".join(str(t) for t in M._TIMES), encoding="utf-8")
    r = subprocess.run([GODOT, "--headless", "--script", str(tmp_path / "run.gd"), "--",
                        os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "godot", "lightshow.gd"), path],
                       capture_output=True, text=True, timeout=120)
    got = [x[1:] for x in r.stdout.split("\n") if x.startswith("@")]
    assert got, r.stdout + r.stderr
    _same(M._py_run(path)[1:], got)


def test_the_preview_paints_a_split_show_like_the_players(tmp_path):
    lights, shows, path = _maker_file(tmp_path)
    src = M._read(os.path.join(M.ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "cabfx.js"))
    comp = [[s[k] if k in CS.lanes_of(s) else None
             for k in ("blades", "speakers", "blades_r", "speakers_r")] for s in shows]
    got = _node_run(tmp_path, "\n".join([
        re.sub(r"^export ", "", src, flags=re.M),
        "const L = %s, S = %s, loops = %s, T = %s, out = [];" % (
            json.dumps([dict(lane=x["lane"], side=x["side"], u=x["u"]) for x in lights]), json.dumps(comp),
            json.dumps([bool(s["loop"]) for s in shows]), json.dumps(M._TIMES)),
        "S.map((s) => s.map((l) => l && l.map(compileStep))).forEach((s, i) => T.forEach((t) => showColours(L, s, loops[i], t).forEach((c) =>",
        "  out.push(c === null ? 'game' : c.toString(16).padStart(6, '0')))));",
        "console.log(out.join('\\n'));"]))
    L, P = PY.load(path)
    want = []
    for s in P:
        for t in M._TIMES:
            row = [PY.show_colour(L, s, k, t) for k in range(len(L))]
            want += ["game" if c is None else "%06x" % c for c in row]
    # steps that ran out: these players give the lights back, the page draws them dark (as Stern's runtime holds them)
    _same(want, ["game" if w == "game" and g == "000000" else g for w, g in zip(want, got)])
    assert len(want) == len(got) and "game" in got


# ---- Write with AI --------------------------------------------------------------------------------------------------
STEP = {"at": 0, "pattern": "chase_up", "color": "#ff0000", "pace": 100}
BACK = dict(STEP, pattern="chase_down")


def test_the_ai_text_says_how_to_split_a_row_with_two_sides():
    text = CW.brief(BASE, LIGHTS)
    assert "# Left and right apart" in text and '"speakers_right"' in text and '"blades_right"' in text
    one = [x for x in LIGHTS if x["lane"] == 0 or x["side"] < 0]              # speakers on one side only
    text = CW.brief(BASE, one)
    assert '"blades_right"' in text and '"speakers_right"' not in text
    assert "apart" not in CW.brief(BASE, [dict(x, side=0) for x in LIGHTS])


def test_a_split_show_goes_to_the_ai_and_comes_back_the_same():
    s = _split(slot=12)
    got, notes = CW.read(CW.show_json(s), s)
    assert [[st["fx"] for st in got[k]] for k in CS.lanes_of(got)] == [["chase_up"], ["chase_up"], ["chase_down"]]
    assert not notes


@pytest.mark.parametrize("left", ["speakers", "speakers_left"])
def test_an_answer_can_split_a_row(left):
    got, _ = CW.read(_ans(**{left: [STEP], left + "_end": 8, "speakers_right": [BACK], "speakers_right_end": 8}), BASE)
    assert got["speakers"][0]["fx"] == "chase_up" and got["speakers_r"][0]["fx"] == "chase_down"
    assert got["speakers_r"][0]["ms"] == 8000 and "blades_r" not in got


def test_an_answer_with_one_row_joins_the_sides_again_and_a_row_left_out_keeps_both():
    s = _split(slot=12)
    got, _ = CW.read(_ans(speakers=[STEP], speakers_end=8), s)
    assert "speakers_r" not in got
    got, _ = CW.read(_ans(blades=[STEP], blades_end=8), s)
    assert got["speakers"] == s["speakers"] and got["speakers_r"] == s["speakers_r"]
    got, notes = CW.read(_ans(speakers_right=[BACK], speakers_right_end=8), BASE)
    assert got["speakers"] == BASE["speakers"] and got["speakers_r"][0]["fx"] == "chase_down" and notes


def test_a_game_with_no_sides_leaves_the_right_out_and_says_so():
    got, notes = CW.read(_ans(speakers=[STEP], speakers_end=8, speakers_right=[BACK], speakers_right_end=8), BASE,
                         sides=(0,))
    assert "speakers_r" not in got and any("no left and right" in n for n in notes)


def test_the_tab_applies_a_split_answer_and_undo_takes_the_split_away(tab):  # noqa: F811
    r = tab.ai_apply(0, _ans(speakers=[STEP], speakers_end=8, speakers_right=[BACK], speakers_right_end=8))
    assert r["ok"] and CS.load(tab._project)[0]["speakers_r"][0]["fx"] == "chase_down"
    assert tab.bring_back(0) and CS.load(tab._project)[0] == CS.norm_show(BASE)


# ---- a show on a song replaced by a longer file ---------------------------------------------------------------------
def test_a_longer_songs_show_is_looked_up_in_the_builds_own_sound_table(tmp_path, monkeypatch):
    """Led Zeppelin LE 1.22's idx 303 made longer: read off the card's own program, its new record had a key no
    descriptor names, so the show was left off the card."""
    from pinball_decryptor.plugins.stern import engine as E
    new, wrong = bytes.fromhex("4dd23b500a0d0000"), bytes.fromhex("49d13b50060e0000")
    monkeypatch.setattr(E, "_params_for", lambda *a, **k: [{"idx": 303, "findkey": wrong}])
    monkeypatch.setattr(E, "_card_descriptor_sites", lambda *a, **k: [])
    monkeypatch.setattr(E, "_card_sites_key", lambda *a, **k: None)
    monkeypatch.setattr(E, "_desc_key_mask", lambda *a, **k: 0)
    monkeypatch.setattr(E, "_sound_id_plays", lambda params, *a: {21: [p["idx"] if p["findkey"] == new else None
                                                                       for p in params]})
    look = lambda **kw: E._cab_sids_for_build(None, [], str(tmp_path), lambda *a: None, "game", "image.bin",  # noqa: E731
                                              [_split(slot=303)], **kw)
    assert look()[303] == []
    assert look(params=[{"idx": 303, "findkey": new}])[303] == [21]
    eng = M._read(E.__file__)
    assert re.search(r"_cab_sids_for_build\(disk_f, parts, grow_work, log, gr_path, img_path, cabs_shows,\s+params=params\)", eng)
