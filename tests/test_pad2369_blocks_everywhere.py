"""PAD-2369: every maker's games run the Blocks editor's blocks, or the palette says why one is left out."""
import glob
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

from pinball_decryptor.plugins.jjp import block_modes as J  # noqa: E402

JJP_PORTS = os.path.join(ROOT, "tools", "jjp_emu", "modes", "ports")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _port(name):
    with open(os.path.join(JJP_PORTS, name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def num(v):
    return {"k": "num", "v": v}


def prog(*do, **kw):
    return dict({"v": 1, "vars": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": list(do)}]}, **kw)


# ------------------------------------------------------------ Jersey Jack
def test_a_jersey_jack_mode_draws_shows_the_gauge_the_number_and_online_counts():
    p = prog({"op": "show", "show": "burst"}, {"op": "show", "show": "burst"}, {"op": "show", "show": "sparkle"},
             {"op": "game_show", "name": "proc_leff_power_hit"}, {"op": "hud_gauge", "value": num(3), "count": 5},
             {"op": "hud_progress", "value": num(1234567)}, {"op": "online_add", "count": "rescued", "by": num(1)})
    assert J.problems(p, {"kit": "jjp", "game_shows": [{"name": "proc_leff_power_hit"}]}) == []
    c = J.to_cpp(p)
    assert c.count("static const struct jm_show_step jb_fx") == 2, "the same ready-made show makes one table"
    for call in ('jm_show(jb_fx0, ', 'jm_show(jb_fx1, ', 'jm_game_show("proc_leff_power_hit");', ", 5, 0xff7800);",
                 "jm_progress(", 'jm_online_add("rescued", '):
        assert call in c, call


def test_jersey_jack_says_what_is_wrong_with_these_blocks():
    out = " ".join(J.problems(prog({"op": "game_show", "name": "nope"}, {"op": "hud_gauge", "value": num(1), "count": 40},
                                   {"op": "online_add", "count": "a b", "by": num(1)}), {"kit": "jjp"}))
    assert "no light show of its own called nope" in out and "1 to 12 pips" in out and "online count" in out


def test_the_palette_offers_a_game_show_only_where_one_is_proven():
    gnr, wonka = _port("GunsNRoses-v03.03"), _port("Wonka-v03.03")
    assert "game_show" in J.catalogue(gnr)["ops"] and "game_show" not in J.catalogue(wonka)["ops"]
    assert {"show", "hud_gauge", "hud_progress", "online_add"} <= set(J.catalogue(wonka)["ops"])


def test_the_show_engine_and_the_editor_agree_on_their_numbers():
    h = _read("tools", "jjp_emu", "blkshow.h")
    got = [w.lower() for w in re.findall(r"\bBS_([A-Z_]+)", h[h.index("enum"):h.index("}", h.index("enum"))])]
    long = {"chase_ring": "chase", "fade_out": "fade"}               # the C names of two of them
    assert [long.get(w, w) for w in got] == list(J.FX_ORDER) + ["count"]
    assert "blkshow.h" in _read("pinball_decryptor", "plugins", "jjp", "custom_modes.py")


def test_lamp_places_are_the_ones_on_the_playfield():
    import jjpport
    dev = {"lamps": [{"symbol": "lp_a", "placed": True, "x_in": 10.05, "y_in": 23.0},
                     {"symbol": "lp_back", "placed": True, "x_in": 1.0, "y_in": -6.0},
                     {"symbol": "lp_none", "placed": False, "x_in": 0, "y_in": 0},
                     {"symbol": "lp_other", "placed": True, "x_in": 1.0, "y_in": 1.0}]}
    assert jjpport.lamp_places(dev, ["lp_a", "lp_back", "lp_none"]) == {"lp_a": [150, 300]}
    p = jjpport.add_shows({"game": "X", "lamps": []}, old={"game_shows": ["s"], "lamp_xy": {"lp_a": [1, 2]}})
    assert p["game_shows"] == ["s"] and p["lamp_xy"] == {"lp_a": [1, 2]}, "a rebuilt report keeps what a game proved"


@pytest.mark.parametrize("name", [os.path.basename(f)[:-5] for f in glob.glob(os.path.join(JJP_PORTS, "*.json"))
                                  if ".live." not in f])
def test_a_ports_lamp_places_name_its_own_lamps(name):
    p = _port(name)
    xy = p.get("lamp_xy") or {}
    assert set(xy) <= set(p.get("lamps") or ())
    assert all(0 <= x <= 320 and 0 <= y <= 620 for x, y in xy.values())


def test_the_light_shows_page_draws_jersey_jacks_lamps():
    from pinball_decryptor.webui.modes_jjp import JjpModesMixin, CM
    tab = JjpModesMixin.__new__(JjpModesMixin)
    label = next(lb for lb in CM.port_labels() if "GunsNRoses" in lb) if hasattr(CM, "port_labels") else "GunsNRoses-v03.03"
    tab._jjp_label = label
    pf = tab.jjp_blocks_playfield()
    assert len(pf["inserts"]) > 300 and pf["why"].endswith("from the list.")


# ------------------------------------------------------------ Pinball Brothers
sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
import pbblocks as PBB  # noqa: E402


def _pb(name):
    with open(os.path.join(ROOT, "tools", "pb_modes", "ports", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def _var_prog(*do):
    return {"v": 1, "vars": [{"name": "g", "reset": "mode"}], "scripts": [
        {"hat": {"kind": "var_changed", "var": "g", "test": "is", "value": 3, "when": "any"}, "do": list(do)}]}


def test_a_pinball_brothers_flippers_block_writes_the_flipper_buttons_without_a_menu():
    """Predator's runtime finds the flippers' drivers by their buttons: with none written it switched nothing off."""
    port = _pb("predator-1.0.1")
    lines = PBB.cfg_lines(_var_prog({"op": "flippers", "to": "off"},
                                    {"op": "online_add", "count": "VUKS", "by": {"k": "var", "n": "g"}}), port, [])
    left, right, _a = PBB.menu_buttons(port)
    assert left is not None and right is not None
    assert any(ln.startswith("bbuttons %d %d " % (left, right)) for ln in lines), lines
    bs = [ln for ln in lines if ln.startswith("bs ")][0]
    assert bs.startswith("bs vchg 0 1 3 ") and " flip 0" in bs and " onadd 'VUKS " in bs, bs
    assert not any(ln.startswith("bbuttons") for ln in PBB.cfg_lines(_var_prog({"op": "log", "text": "x"}), port, []))


def test_the_flippers_block_is_only_where_the_board_has_a_flipper_line():
    for p in glob.glob(os.path.join(ROOT, "tools", "pb_modes", "ports", "*.json")):
        name = os.path.basename(p)[:-5]
        port = _pb(name)
        assert ("flippers" in PBB.catalogue(port)["ops"]) == (port["proto"] == "fast"), name


def test_pinball_brothers_words_are_in_the_same_order_in_the_c():
    got = re.search(r"PB_W\[\][^{]*\{(.*?)\};", _read("tools", "padvm", "pbblocks.h"), re.S).group(1)
    got = re.findall(r'"([^"]+)"', got)
    assert got[-len(PBB.WORDS):] == list(PBB.WORDS) or got == list(PBB.WORDS)
