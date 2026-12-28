"""PAD-2574: a picked shot lights up on the playfield on every maker whose modes have a Playfield page.

* core/shot_places.py: the shots at their lights or switches, and the flippers, for Jersey Jack, Pinball Brothers,
  Spooky and Barrels of Fun; the flippers of the Spike 3 titles;
* the pages' own calls answer with them, and a game with nothing placed keeps the plain outline and the list;
* core/shotpath.js draws a sensible path to them, and none where no flipper shoots (Node).
"""
import glob
import json
import os
import re
import types

import pytest

from pinball_decryptor.core import shot_places as SP
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import playfield_art as PA
from tests.test_pad2564_shot_path import _aims, _latest, _shot, needs_node

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: game: (at least this many shots placed, by a light at least once)
GAMES = {"Godfather": (50, True), "GunsNRoses": (55, True), "Wonka": (35, True),
         "queen": (30, True), "abba": (25, True), "alien": (20, True), "predator": (18, True),
         "halloween_78": (38, False), "ultraman": (38, False),
         "bonjovi": (60, False), "dune": (50, False), "labyrinth": (40, False), "winchester": (55, False),
         # PAD-2593: American, Dutch, Chicago Gaming, Pedretti and Stern Spike 1
         "bbq": (30, True), "galactic_tank_force": (45, True), "hot_wheels": (33, True), "houdini": (45, True),
         "legends_of_valhalla": (28, True), "oktoberfest": (50, True), "big_lebowski": (45, True), "AAIW": (20, True),
         "AFM": (25, True), "CC": (27, True), "CC117": (27, True), "MB": (37, True), "MM": (30, True), "FH2": (25, True),
         "TOTAN": (33, True), "GOT_LE": (34, True), "KISS_LE": (30, True), "ghostbusters_le": (18, False),
         "can_crusher": (15, False), "WN": (15, False), "primus": (15, False)}


def _ports():
    """{game: (port file's name, port)} of every maker, the newest build of each."""
    got = {}
    for folder in sorted({f for folders in SP._PORTS.values() for f in folders}):
        for path in sorted(glob.glob(os.path.join(ROOT, "tools", *folder, "*.json"))):
            if not path.endswith(".live.json"):
                with open(path, encoding="utf-8") as f:
                    port = json.load(f)
                got[port["game"]] = (os.path.basename(path)[:-5], port)
    return got


PORTS = _ports()


@pytest.mark.parametrize("game", sorted(GAMES))
def test_the_shots_and_flippers_stand_on_the_field(game):
    floor, lights = GAMES[game]
    f = SP.field(PORTS[game][1])
    assert f["placed"] >= floor
    assert any(not i.get("sw") for i in f["inserts"]) == lights
    up = f["aim"]["flippers"]
    for x, y in [(i["x"], i["y"]) for i in f["inserts"] if i["shots"]] + list(up.values()):
        assert 0 <= x <= f["w"] and 0 <= y <= f["h"], (x, y)
    assert up["left"][0] < up["right"][0] and f["aim"]["low"] < up["left"][1]
    # a switch's marker is only for a shot no light marks, and never for a button
    lit = {s for i in f["inserts"] if not i.get("sw") for s in i["shots"]}
    marks = [s for i in f["inserts"] if i.get("sw") for s in i["shots"]]
    assert not lit & set(marks) and len(marks) == len(set(marks))
    assert not [s for s in marks if re.search(r"button|coin|tilt|trough|door", s, re.I)]
    assert set(marks) <= set(PORTS[game][1]["switches"])


def test_a_game_with_nothing_placed_says_so():
    rest = {g for g, (_n, p) in PORTS.items() if not SP.placed(p)}
    assert rest == set(PORTS) - set(GAMES)
    assert SP.field(PORTS["Hobbit"][1])["inserts"] == [] and SP.aim("Hobbit") == {} == SP.aim(None)
    assert not SP.placed(None)


@needs_node
def test_the_paths_come_from_the_flipper_across():
    asks, where = [], []
    for game in sorted(GAMES):
        f = SP.field(PORTS[game][1])
        for n in sorted({n for i in f["inserts"] for n in i["shots"]}):
            asks.append([f, _shot(n)])
            where.append((game, n, f))
    drawn = dict.fromkeys(GAMES, 0)
    for (game, n, f), got in zip(where, _aims(asks)):
        assert got["lamps"], (game, n)
        if re.search(r"out_?lane|in_?lane|sling|drain", n, re.I):
            assert not got["from"], (game, n)
        if not got["from"]:
            continue
        drawn[game] += 1
        up, to = f["aim"]["flippers"], next(i for i in f["inserts"] if i["name"] == got["to"])
        if SP.route_name(n) in f["aim"]["from"]:
            assert got["from"] == up[f["aim"]["from"][SP.route_name(n)]], (game, n)
        elif to["x"] < f["w"] * 0.25:
            assert got["from"] == up["right"], (game, n)
        elif to["x"] > f["w"] * 0.75:
            assert got["from"] == up["left"], (game, n)
    assert all(n >= (15 if GAMES[g][0] >= 27 else 5) for g, n in drawn.items()), drawn


@needs_node
def test_a_shot_named_as_no_flippers_gets_its_light_alone():
    f = SP.field(PORTS["halloween_78"][1])
    assert f["aim"]["from"]["middle_left_target"] == ""
    mid, ramp = _aims([[f, _shot("middle_left_target")], [f, _shot("middle_ramp")]])
    assert mid["lamps"] and mid["from"] is None and ramp["from"]


@needs_node
def test_ac_dcs_lower_playfield_is_shot_from_its_own_flippers():
    p = _latest()["ac_dc_remastered"]
    aim = PA.shot_flippers(p.game_dir)
    port = p.port if os.path.isabs(p.port) else os.path.join(MP.PORTS_DIR, p.port)
    pf = {"aim": aim, "inserts": [{"name": i["name"], "x": i["x"], "y": i["y"], "shots": PA.insert_shots(p, i["shot"])}
                                  for i in PA.insert_places(port)]}
    names = {SP.route_name(n): n for i in pf["inserts"] for n in i["shots"]}
    assert set(aim["from"]) <= set(names)
    left, right, orbit = _aims([[pf, _shot(names[n])] for n in ("low_pf_l_loop", "low_pf_r_loop", "left_orbit")])
    assert left["from"] == aim["flippers"]["lower_right"] and right["from"] == aim["flippers"]["lower_left"]
    assert orbit["from"] == aim["flippers"]["right"]


@pytest.mark.parametrize("ns, module, mixin, label, game", [
    ("jjp", "modes_jjp", "JjpModesMixin", "_jjp_label", "Godfather"),
    ("pb", "modes_pb", "PbModesMixin", "_pb_label", "queen"),
    ("spk", "modes_spooky", "SpookyModesMixin", "_spk_label", "halloween_78"),
    ("bof", "modes_bof", "BofModesMixin", "_bof_label", "dune")])
def test_the_playfield_page_answers(ns, module, mixin, label, game):
    import importlib
    cls = getattr(importlib.import_module("pinball_decryptor.webui." + module), mixin)
    tab = cls.__new__(cls)
    setattr(tab, label, PORTS[game][0])
    pf = getattr(tab, "%s_blocks_playfield" % ns)()
    want = SP.field(PORTS[game][1])
    assert pf["plain"] and pf["inserts"] == want["inserts"] and pf["aim"] == want["aim"]
    assert (pf["w"], pf["h"]) == (want["w"], want["h"]) and pf["why"] and pf["why_lights"]
    setattr(tab, label, "")
    none = getattr(tab, "%s_blocks_playfield" % ns)()
    assert none["inserts"] == [] and none["why"].endswith("from the list.")
    # the page asks for it by name, and the picker opens where a shot is placed
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", module + ".py"), encoding="utf-8") as f:
        src = f.read()
    assert 'choices["playfield_rpc"] = "modes.%s_blocks_playfield"' % ns in src and 'choices["field_shots"] = ' in src


def test_the_row_of_the_feature_table():
    def mfr(key, era=""):
        return types.SimpleNamespace(key=key, _era=era)
    assert all(SP.offered(mfr(k)) for k in ("jjp", "pb", "spooky", "bof"))
    assert SP.offered(mfr("stern", "spike2")) and SP.offered(mfr("stern", "spike3"))
    # PAD-2593: and on the rest whose modes pick shots; a maker or a Stern of an era with no modes has none
    assert all(SP.offered(mfr(k)) for k in ("ap", "dp", "cgc", "pedretti")) and SP.offered(mfr("stern", "spike1"))
    assert not SP.offered(mfr("stern", "sam")) and not SP.offered(mfr("stern", "whitestar")) and not SP.offered(mfr("williams"))
