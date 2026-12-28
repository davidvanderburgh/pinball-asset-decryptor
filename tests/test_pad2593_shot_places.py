"""PAD-2593: a picked shot lights up on the playfield on American, Dutch, Chicago Gaming, Pedretti and Stern Spike 1 too.

tests/test_pad2574_shot_places.py checks every game's places and paths; here, what is new: a places file's own lights, the
generated makers' pages, and the picker beside the shot lists of the mode forms.
"""
import json
import math
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import shot_places as SP
from tests.test_pad2574_shot_places import PORTS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")


def _read(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return f.read()


def _at(game, shot):
    return [(i["x"], i["y"]) for i in SP.field(PORTS[game][1])["inserts"] if shot in i["shots"]]


@pytest.mark.parametrize("game, left, right", [
    ("AFM", "left_outlane", "right_outlane"), ("CC", "left_outlane", "right_outlane"), ("MM", "left_outlane", "right_outlane"),
    ("MB", "left_outlane", "right_outlane"), ("GOT_LE", "left_outlane", "right_outlane"),
    ("GOT_LE", "left_return_lane", "right_return_lane"), ("bbq", "leftOutlane", "rightOutlane"),
    ("hot_wheels", "leftOutlane", "rightOutlane"), ("houdini", "leftOutlane", "rightOutlane"),
    ("ghostbusters_le", "left_outlane", "right_slingshot"), ("can_crusher", "left_outlane", "right_outlane")])
def test_the_outlanes_are_low_on_their_own_sides(game, left, right):
    f = SP.field(PORTS[game][1])
    (lx, ly), (rx, ry) = _at(game, left)[0], _at(game, right)[0]
    assert lx < f["w"] * 0.25 and rx > f["w"] * 0.6
    assert min(ly, ry) > f["h"] * 0.55 and abs(ly - ry) < f["h"] * 0.08


def test_game_of_thrones_lights_are_at_their_own_switches():
    """Its table counts the lights one on from the game: joined without that, the left bank was down by the outlane."""
    port = PORTS["GOT_LE"][1]
    sw = SP.places("GOT_LE")["switches"]
    for shot in ("left_top_lane", "right_top_lane", "left_return_lane", "right_return_lane", "left_outlane", "right_outlane"):
        assert min(math.dist(p, sw[shot]) for p in _at("GOT_LE", shot)) < 60, shot
        assert abs(_at("GOT_LE", shot)[0][0] - sw[shot][0]) < 5, shot
    top, mid, low = (_at("GOT_LE", "3_bank_drop_tgt_" + n)[0] for n in ("top", "mid", "btm"))
    assert math.dist(top, mid) < 25 and math.dist(mid, low) < 25 and top[1] < mid[1] < low[1]
    # and its upper playfield is nothing the bottom flippers reach
    aim = SP.field(port)["aim"]["from"]
    assert all(aim[SP.route_name(s)] == "" for s in port["switches"] if s.startswith("up_"))


def test_a_places_files_lights_win_over_the_ports_and_can_have_several_bulbs():
    port = {"game": "AFM", "switches": ["left_ramp"], "lamps": ["a", "b"], "lamp_xy": {"a": [1, 2], "b": [3, 4]}}
    data = {"size": [300, 600], "lamps": {"A": [[10, 20], [30, 40]], "gone": [5, 5]}}
    was, SP.places = SP.places, lambda game: data
    try:
        assert [(i["name"], i["x"], i["y"]) for i in SP.field(port)["inserts"]] == [("a", 10, 20), ("a", 30, 40)]
        del data["lamps"]
        assert [(i["name"], i["x"], i["y"]) for i in SP.field(port)["inserts"]] == [("a", 1, 2), ("b", 3, 4)]
    finally:
        SP.places = was


def test_cabinet_parts_are_never_on_the_playfield():
    for s in ("eosL", "rugEOSBack", "bowlingEOSR", "flipperLwL", "flipperMwL", "menu1", "credit4", "dollar", "left_flipper_eos"):
        assert SP._OFF_FIELD.search(s), s
    for s in ("leftFlipperLane", "switch_under_flipper", "gooseTarget", "videoscoop"):
        assert not SP._OFF_FIELD.search(s), s


@pytest.mark.parametrize("key, game", [("ap", "legends_of_valhalla"), ("dp", "AAIW"), ("dp", "big_lebowski"), ("cgc", "AFM"),
                                       ("pedretti", "FH2"), ("spike1", "GOT_LE")])
def test_the_page_of_each_maker_answers(key, game, monkeypatch, tmp_path):
    from pinball_decryptor.core import config
    # the page puts the title's example modes in the settings folder, where a later test's Write would find them
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    from pinball_decryptor.webui import modes_proc as MP
    ns, cls = _mixin(MP, key)
    tab = cls.__new__(cls)
    setattr(tab, "_%s_label" % ns, PORTS[game][0])
    pf = getattr(tab, "%s_blocks_playfield" % ns)()
    want = SP.field(PORTS[game][1])
    assert want["inserts"] and pf["inserts"] == want["inserts"] and pf["aim"] == want["aim"] and pf["why"]


def _mixin(MP, key):
    ns = {"ap": "apm", "dp": "dpm", "spike1": "s1m", "cgc": "cgm", "pedretti": "pgm"}[key]
    for v in vars(MP).values():
        if isinstance(v, type) and hasattr(v, ns + "_blocks_playfield"):
            return ns, v
    raise AssertionError(key)


def test_every_makers_form_says_whether_its_shots_have_places():
    for name in ("jjp", "pb", "spooky", "bof"):
        assert re.search(r'st\["field_shots"\] = SP\.placed\(port, ', _read(ROOT, "pinball_decryptor", "webui", "modes_%s.py" % name)), name


def test_the_shot_lists_of_the_forms_have_the_picker():
    src = _read(STATIC, "tabs", "modes_jjp.js")
    lists = re.findall(r"<\$\{NamePick\}[^>]*names=\$\{names\.switches\}[^>]*>", src)
    assert len(lists) == 4 and all("field=" in t for t in lists)
    # the picker is there only where the game has places
    assert "${field ? html`<${PickShots} " in src


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_press_adds_a_shot_and_a_second_takes_it_out(tmp_path):
    """The form's own pick, as the picker calls it: the list keeps its order and has each shot once."""
    src = _read(STATIC, "tabs", "modes_jjp.js")
    body = re.search(r"  const pick = \(n\) => \{.*?\n  \};\n", src.replace("\r\n", "\n"), re.S).group()
    js = ("let value = 'a b'; const multi = true, sep = ' '; const words = (v) => (v || '').split(/\\s+/).filter(Boolean);"
          "const split = words; const setOpen = () => {}; const put = (v) => { value = v; };" + body
          + "const out = []; for (const n of ['c', 'a', 'c']) { pick(n); out.push(value); } console.log(JSON.stringify(out));")
    p = tmp_path / "pick.js"
    p.write_text(js, encoding="utf-8")
    got = subprocess.run(["node", str(p)], capture_output=True, text=True, check=True)
    assert json.loads(got.stdout) == ["a b c", "b c", "b"]
