"""PAD-2564: a shot picked in a mode pulses its light on the playfield picture and draws the ball's path to it.

* the flippers come from the title's route file, on the picture the port places its inserts on (every Spike 2 title);
* core/shotpath.js: which lights, which flipper, and no path for what no flipper makes (Node);
* the page: the motion's end state is what a page that holds still shows.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import playfield_art as PA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
ROUTES = os.path.join(ROOT, "tools", "spike2_emu", "routes")
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def _latest():
    """{game folder: profile} of the newest build of every ported title."""
    return {p.game_dir: p for p in (MP.profile(k) if isinstance(k, str) else k for k in MP.profiles())}


def _field(p):
    port = p.port if os.path.isabs(p.port) else os.path.join(MP.PORTS_DIR, p.port)
    return {"aim": PA.shot_flippers(p.game_dir),
            "inserts": [{"name": i["name"], "x": i["x"], "y": i["y"],
                         "shots": PA.insert_shots(p, i["shot"])} for i in PA.insert_places(port)]}


def _aims(asks):
    """[{lamps, to, from, d}] of core/shotpath.js for [[pf, pick]]."""
    url = "file:///" + os.path.join(_STATIC, "js", "core", "shotpath.js").replace("\\", "/").lstrip("/")
    js = ("import { aimFor, pathTo } from %s;\nlet t = ''; for await (const c of process.stdin) t += c;\n"
          "console.log(JSON.stringify(JSON.parse(t).map(([pf, pick]) => { const a = aimFor(pf, pick);\n"
          "  return { lamps: a.lamps.map((i) => i.name), to: a.to && a.to.name, from: a.from, d: a.from ? pathTo(a.from, a.to) : '' }; })));"
          % json.dumps(url))
    run = subprocess.run([shutil.which("node"), "--input-type=module", "-e", js], input=json.dumps(asks),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def _shot(name):
    return {"kind": "shot", "name": name, "n": 1}


def test_every_spike2_title_that_places_its_shots_has_its_flippers():
    seen = 0
    for game, p in _latest().items():
        f = _field(p)
        if not any(i["shots"] for i in f["inserts"]):
            continue
        if not os.path.exists(os.path.join(ROUTES, game + ".json")):
            assert p.arch == "a64", "%s places its shots and has no route file" % game        # the Spike 3 titles
            assert {"left", "right"} <= set(f["aim"]["flippers"]), game        # PAD-2574: core/shot_places.py
            continue
        aim = f["aim"]
        assert {"left", "right"} <= set(aim["flippers"]), game
        with open(os.path.join(ROUTES, game + ".json"), encoding="utf-8") as fh:
            w, h = json.load(fh)["picture"]
        # one picture for both: every shot's light and flipper stands on it
        for x, y in [(i["x"], i["y"]) for i in f["inserts"] if i["shots"]] + list(aim["flippers"].values()):
            assert 0 <= x <= w and 0 <= y <= h, (game, x, y)
        assert 0 < aim["low"] < min(aim["flippers"][s][1] for s in ("left", "right")), game
        seen += 1
    assert seen > 20


def test_a_title_without_a_readable_route_file_has_no_flippers(tmp_path, monkeypatch):
    assert PA.shot_flippers("no_such_game") == {} == PA.shot_flippers("") == PA.shot_flippers(None)
    (tmp_path / "routes").mkdir()
    monkeypatch.setattr(MP, "PORTS_DIR", str(tmp_path / "modes" / "sdk" / "ports"))
    for bad in ("{", "[]", "{}", '{"flippers": {"left": {}}, "picture": [1, 2]}'):
        (tmp_path / "routes" / "x.json").write_text(bad, encoding="utf-8")
        assert PA.shot_flippers("x") == {}, bad


@needs_node
def test_a_godzilla_shot_is_drawn_from_the_flipper_that_makes_it():
    f = _field(_latest()["godzilla_le"])
    up = f["aim"]["flippers"]
    left, right, building, lane, none, lamp = _aims([
        [f, _shot("Left ramp")], [f, _shot("Right ramp")], [f, _shot("Building")], [f, _shot("Left return lane")],
        [f, _shot("Start button")], [f, {"kind": "lamp", "name": "LEFT RAMP"}]])
    assert left["from"] == up["right"] and left["lamps"] == [left["to"]] == ["LEFT RAMP"]
    assert left["d"].startswith("M164.9 561.3Q") and left["d"].endswith(" 69 272")
    assert right["from"] == up["left"] and right["to"] == "RIGHT RAMP"
    assert building["from"] == up["right"]
    assert lane["lamps"] and lane["from"] is None               # no flipper shoots a return lane: its light only
    assert none["lamps"] == [] and none["from"] is None
    assert lamp["lamps"] == ["LEFT RAMP"] and lamp["from"] is None


@needs_node
def test_every_titles_shots_get_a_path_or_only_their_light():
    asks, where = [], []
    for game, p in _latest().items():
        f = _field(p)
        for n in sorted({n for i in f["inserts"] for n in i["shots"]}):
            asks.append([f, _shot(n)])
            where.append((game, n, f["aim"]))
    drawn = 0
    for (game, n, aim), got in zip(where, _aims(asks)):
        assert got["lamps"], (game, n)
        if got["from"]:
            assert got["from"] in list(aim["flippers"].values()) and re.fullmatch(r"M[-\d. ]+Q[-\d. ]+", got["d"]), (game, n)
            drawn += 1
        if re.search(r"return lane|outlane|sling|drain", n, re.I):
            assert not got["from"], (game, n)
    assert drawn > 300
    assert not [n for _g, n, _a in where if "button" in n.lower()]      # Jaws: a button's bit on an insert is no shot of its


def test_a_buttons_bit_on_an_insert_is_not_its_shot():
    p = _latest()["jaws_le"]
    mask = next(i["shot"] for i in PA.insert_places(os.path.join(MP.PORTS_DIR, p.port)) if i["name"] == "QUICKSHOT")
    assert any(m & mask for n, m in p.shots if n == "Both flipper buttons") and PA.insert_shots(p, mask) == []


@needs_node
def test_two_lights_of_a_shot_and_fields_without_flippers():
    aim = {"flippers": {"left": [100, 500], "right": [200, 500]}, "low": 420, "from": {"odd_shot": "left"}}

    def pf(*at, **more):
        return dict({"aim": aim, "inserts": [{"name": "L%d" % k, "x": x, "y": y, "shots": ["Odd shot!", "Two"]}
                                             for k, (x, y) in enumerate(at)]}, **more)
    line, apart, low, named, bare = _aims([
        [pf((80, 260), (110, 320)), _shot("Two")],              # one line up the shot: on to the far one
        [pf((60, 350), (30, 200), (150, 200)), _shot("Two")],   # apart: the first the ball meets
        [pf((60, 450), (60, 300)), _shot("Two")],               # one of them in the lane: the other is aimed at
        [pf((40, 300)), _shot("Odd shot!")],                    # its route names the flipper
        [pf((40, 300), aim={}), _shot("Two")]])
    assert line["to"] == "L0" and line["lamps"] == ["L0", "L1"]
    assert apart["to"] == "L0"
    assert low["to"] == "L1" and low["lamps"] == ["L0", "L1"]
    assert named["from"] == [100, 500]
    assert bare["lamps"] == ["L0"] and bare["from"] is None


def test_at_rest_the_path_stays_and_the_ball_and_rings_are_gone():
    with open(os.path.join(_STATIC, "css", "tabs", "modes.css"), encoding="utf-8") as f:
        css = f.read()
    for gone in (".pf-ball", ".pf-ring"):
        assert "opacity: 0;" in re.search(r"^%s \{([^}]*)\}" % re.escape(gone), css, re.M).group(1)
    assert "opacity" not in re.search(r"^\.pf-path \{([^}]*)\}", css, re.M).group(1)
    assert "prefers-reduced-motion: reduce) { .pf-play * { animation: none !important; } }" in css
